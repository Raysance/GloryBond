"""Synthetic projections and model doubles only. No network or player data."""

import asyncio
import datetime as dt
import json
import sqlite3
import unittest
from unittest.mock import Mock, patch

from glorybond.features.game import annual_dialog as dialog
from glorybond.features.game import annual_questions as answers
from glorybond.features.game.annual_cache import Views
from glorybond.storage.annual_archive import AnnualArchive


def fixture():
    first = dt.datetime(2026, 8, 5, 23, 1, tzinfo=answers.CN)
    return [
        {
            "start": first + dt.timedelta(hours=i * 2),
            "end_s": 125 + i,
            "hero": hero,
            "lane": "中路",
            "mode": "排位",
            "team": ({"同伴": {"hero": "船长", "mvp": False}} if i == 0 else {}),
            "outcome": outcome,
            "mvp": i == 0,
            "gold": 10000,
            "kills": 3,
            "deaths": 1,
            "assists": 7,
            "_match": f"private-{i}",
            "items": ["装备"],
            "raw": {"login": "skip"},
        }
        for i, (hero, outcome) in enumerate(
            [("星辰", "胜利"), ("星辰", "失败"), ("焰火", "胜利")]
        )
    ]


def call(name, **kwargs):
    fn = {"name": name, "arguments": json.dumps(kwargs)}
    return {"message": {"tool_calls": [{"id": "test", "function": fn}]}}


class FakeModel:
    def __init__(self, *sql):
        self.log = []
        self.plans = list(sql)

    async def complete(self, messages, tools, emit, **opts):
        self.log.append((messages, tools, opts))
        if tools:
            plan = self.plans.pop(0)
            args = plan if isinstance(plan, dict) else {"sql": plan}
            return call("query_battles", **args)
        await emit("content", "共有一局，胜率 ")
        await emit("content", "100.00%。")
        return {"message": {"content": "共有一局，胜率 100.00%。"}}


class DataTests(unittest.TestCase):
    def setUp(self):
        self.view = answers.Snapshot(fixture())

    def test_data_minimization_and_aggregate(self):
        saved = json.dumps(self.view.export())
        self.assertNotIn("private-", saved)
        self.assertNotIn("login", saved)
        view = answers.Snapshot.restore(json.loads(saved))
        self.assertEqual(view.marker, self.view.marker)
        result = answers.run_query(
            view.full, "SELECT count(*),sum(win),sum(mvp) FROM games"
        )
        self.assertEqual(result["rows"], [(3, 2, 1)])
        sql = "SELECT mate,sum(my_mvp),sum(mvp),count(*) FROM mates GROUP BY mate"
        self.assertEqual(
            answers.run_query(view.full, sql)["rows"][0], ("同伴", 1, 0, 1)
        )

    def test_many_chips_only_intersect(self):
        scope = {
            "hero": "星辰",
            "mate": "同伴",
            "partnerHero": "船长",
            "hour": 23,
            "lane": "中路",
            "month": 8,
            "match": "08.05 23:01",
        }
        self.assertEqual(len(self.view.narrow(scope)), 1)
        self.assertFalse(self.view.narrow({**scope, "hour": 1}))
        self.assertFalse(self.view.narrow({"mate": "其他人"}))
        self.assertEqual(len(self.view.narrow({"hero": "星辰"})), 2)
        self.assertNotIn("同伴", answers.packed(self.view.narrow({"hero": "焰火"})))

    def test_scope_validation_and_untrusted_inputs(self):
        for f in [
            {"role": "123"},
            {"month": True},
            {"hour": 24},
            {"match": "02.30 00:00"},
            {"hero": "星"},
            {"partnerHero": "船长"},
            {"lane": "other"},
            {"mate": "其他人"},
            {"month": "1"},
            ["英雄"],
        ]:
            with self.subTest(case=f):
                self.assertFalse(answers.checked(f, {"星辰"}, self.view.friends))
        for body in [
            {"q": " "},
            {"q": "ok", "extra": 1},
            {"q": "x", "turn": "bad"},
            {"q": "ok", "fresh": 1},
            {"q": "a" * 161},
        ]:
            with self.assertRaises(ValueError):
                dialog.parse_request(json.dumps(body), set(), set())

    def test_tables_read_only_and_bounded(self):
        for sql in [
            "UPDATE games SET win=0",
            "SELECT 1",
            "SELECT * FROM sqlite_master",
            "PRAGMA table_list",
            "ATTACH DATABASE ':memory:' AS example",
            "SELECT load_extension('missing') FROM games",
            "SELECT count(*) FROM games; SELECT count(*) FROM games",
            "WITH totals AS (SELECT 1) DELETE FROM games",
            "SELECT randomblob(500) FROM games",
            "SELECT count(*) FROM games WHERE month='2026-10'",
            "SELECT * FROM power;DELETE FROM games",
        ]:
            with self.subTest(case=sql), self.assertRaises((ValueError, sqlite3.Error)):
                answers.run_query(self.view.full, sql)
        self.assertTrue(
            answers.run_query(
                self.view.full, "SELECT a.hero FROM games a, games b, games c"
            )["truncated"]
        )

    def test_rating_requires_unambiguous_side_and_consent(self):
        game = fixture()[0]
        player = {
            "mvp": False,
            "hero": "星辰",
            "lane": "中路",
            "relation": "self",
            "name": None,
            "skill": "闪现",
            "damage": 20,
            "tank": 20,
            "participation": None,
            "towers": 1,
            "heal": 0,
        }
        game["players"] = [player, {**player, "relation": "opponent"}]
        me = {
            "me": True,
            "side": "op",
            "hero": "星辰",
            "own": 5,
            "team": 22,
            "rival": 23,
            "average": 22.5,
            "own_tier": None,
            "enemy_tier": None,
            "bots": False,
            "rivals": None,
            "auth": "false",
        }
        op = {**me, "side": "my", "me": False, "auth": "true", "own": 7}
        power, rows = answers.project_details(1, game, [me, op])
        self.assertIsNone(power[1])
        self.assertEqual(power[2:6], (22, 23, 22.5, -1))
        self.assertIsNone(rows[0][18])
        self.assertEqual(rows[1][18], 7)
        _, rows = answers.project_details(1, game, [me, op, op])
        self.assertIsNone(rows[1][18])

    def test_archive_drops_unregistered_teammates_and_opponent_identity(self):
        db = AnnualArchive.__new__(AnnualArchive)
        db.hero_names = {"1": "星辰"}
        db.sql = "q"
        db.lineup_sql = "r"
        db.roster = {"pal": "熟人"}
        db.connection = Mock()
        conn = db.connection.return_value.__enter__ = Mock()
        db.connection.return_value.__exit__ = Mock(return_value=False)
        game = {
            "seq": 6,
            "end_s": 120,
            "start_s": 50,
            "hero": "未知英雄(1)",
            "icon": "1",
            "lane": 1,
        }
        keys = "mvp score kills deaths assists gold skill damage tank participation towers heal lane"
        member = {
            **dict.fromkeys(keys.split()),
            "seq": 6,
            "end_s": 120,
            "hero": "星辰",
            "mate": "pal",
            "relation": "teammate",
        }
        actor = [
            member,
            {**member, "relation": "opponent"},
            {**member, "mate": "not_enabled"},
            {**member, "end_s": 121},
            {**member, "seq": 3},
        ]
        conn.return_value.execute.return_value.fetchall.side_effect = [[game], actor]
        (row,) = db.query()
        self.assertEqual(row["hero"], "星辰")
        self.assertEqual(list(row["team"]), ["熟人"])
        self.assertEqual([p["name"] for p in row["players"]], ["熟人", None, None])
        self.assertNotIn("not_enabled", repr(row))

    def test_followup_selection_requires_one_filtered_source(self):
        view = self.view
        for sql in [
            "select count(*) from games where hour = 23",
            "select avg(g.gold) from games g where g.hour = 23",
            "select count(*) from mates where mate = '同伴'",
        ]:
            with self.subTest(sql=sql):
                sample = answers.selected_games(view, view.rows, view.full, sql, 3)
                self.assertEqual(sample.narrow(view, view.rows), view.rows[:1])
                self.assertEqual(sample.narrow(view, view.rows[1:]), [])
                self.assertEqual(
                    sample.narrow(answers.Snapshot(fixture()[:1]), view.rows), []
                )
        for sql in [
            "select * from games where hour=0",
            "select * from games where hour>=0",
            "select hour from games where hour>0 group by hour",
            "select * from games where hour>0 order by kills desc limit 1",
            "select distinct hero from games where win=1",
            "select * from games g join mates m on g.id=m.id where g.win=1",
            "select * from games where id in (select id from mates)",
            "select sum(case when win then 1 end) from games where hour=1",
            "select row_number() over () from games where hour=1",
            "select * from sqlite_master where name='games'",
            "select * from games where broken = 1",
            "delete from games where win=1",
        ]:
            with self.subTest(sql=sql):
                self.assertIsNone(
                    answers.selected_games(view, view.rows, view.full, sql, 3)
                )

    def test_full_sample_survives_a_short_preview(self):
        view = answers.Snapshot(fixture() * 35)
        sql = "select id from games where hour=23"
        self.assertTrue(answers.run_query(view.full, sql)["truncated"])
        sample = answers.selected_games(view, view.rows, view.full, sql, 105)
        self.assertEqual(len(sample.narrow(view, view.rows)), 35)
        self.assertEqual(len(sample.included), 106)

    def test_turns_are_scoped_and_expire(self):
        turns = dialog.Turns(ttl=10)
        with patch.object(dialog.time, "monotonic", return_value=12):
            key = turns.remember("A", {"hero": "星辰"}, [], "谁", "同伴")
            self.assertEqual(
                turns.read("A", key, {"hero": "星辰"}), ([["谁", "同伴"]], None)
            )
            self.assertFalse(turns.read("B", key, {"hero": "星辰"}))
            self.assertFalse(turns.read("A", key, {}))
        with patch.object(dialog.time, "monotonic", return_value=23):
            self.assertFalse(turns.read("A", key, {"hero": "星辰"}))


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_scopes_followups_without_exposing_private_game_indices(self):
        class Cache:
            data = answers.Snapshot(fixture())

            async def get(self, force):
                return self.data

        cache = Cache()
        turns = dialog.Turns()
        scope = {"hero": "星辰"}

        async def ask(args, turn=""):
            model = FakeModel(args)
            events = [
                json.loads(raw)
                async for raw in dialog.answer_stream(
                    "A",
                    ("胜率", scope, turn, False),
                    cache=cache,
                    turns=turns,
                    model=model,
                    validate=lambda: None,
                )
            ]
            self.assertNotIn("_sample", repr(events))
            self.assertEqual(events[-1]["kind"], "done")
            result = json.loads(model.log[-1][0][-1]["content"])["查询结果"][0]
            return events[-1]["value"]["turn"], result["rows"], model.log[0][1]

        turn, values, tools = await ask(
            "select count(*),sum(win) from games where hour=23"
        )
        self.assertEqual(values, [[1, 1]])
        self.assertEqual(tools, [answers.TOOL])
        self.assertIsNone(turns.read("B", turn, scope))
        self.assertIsNone(turns.read("A", turn, {}))
        query = "select count(*),sum(win) from games"
        next_turn, values, tools = await ask({"base": "继续上轮", "sql": query}, turn)
        self.assertEqual(values, [[1, 1]])
        self.assertEqual(tools, [answers.FOLLOWUP_TOOL])
        next_turn, values, _ = await ask({"base": "另选范围", "sql": query}, next_turn)
        self.assertEqual(values, [[2, 1]], "switching scope must keep the page hero")
        self.assertIsNone(turns.read("A", next_turn, scope)[1])

    async def test_changed_projection_does_not_reuse_stale_slots(self):
        view = answers.Snapshot(fixture())
        sample = answers.selected_games(
            view, view.rows, view.full, "select count(*) from games where hour=23", 3
        )
        model = FakeModel({"base": "继续上轮", "sql": "select count(*) from games"})
        reply = await answers.ask(
            model,
            "这几局",
            {},
            view,
            [],
            answers.ignore,
            renew=asyncio.sleep(0, result=answers.Snapshot(fixture()[:2])),
            sample=sample,
        )
        self.assertFalse(reply["queried"])
        self.assertEqual(len(model.log), 1)
        self.assertIn("重新", reply["text"])
        previous = len(model.log)
        stale = await answers.ask(
            model,
            "刚才那批",
            {},
            answers.Snapshot(fixture()[:2]),
            [],
            answers.ignore,
            sample=sample,
        )
        self.assertFalse(stale["queried"])
        self.assertEqual(len(model.log), previous)

    async def test_match_links_use_unique_in_scope_start_times(self):
        view = answers.Snapshot(fixture())
        reply = await answers.ask(
            FakeModel("SELECT started,mode FROM games ORDER BY started LIMIT 1"),
            "最早一局",
            {},
            view,
            [],
            answers.ignore,
        )
        self.assertEqual(reply["matches"], ["08.05 23:01"])
        scoped = view.narrow({"hero": "星辰"})
        table = {"columns": ["started"], "rows": [["2026-08-06 03:01"]]}
        self.assertFalse(answers.match_references(scoped, [("", table)]))
        table["rows"] = [["2026-08-05 23:01"]]
        self.assertFalse(answers.match_references(scoped * 2, [("", table)]))
        table["truncated"] = True
        self.assertFalse(answers.match_references(scoped, [("", table)]))

    async def test_only_one_tool_repair_and_refresh(self):
        model = FakeModel("SELECT missing FROM games", "SELECT count(*) FROM games")
        view = answers.Snapshot(fixture())
        newer = answers.Snapshot(fixture()[:1])
        reply = await answers.ask(
            model,
            "胜率",
            {},
            view,
            [],
            answers.ignore,
            renew=asyncio.sleep(0, result=newer),
        )
        self.assertTrue(reply["queried"])
        self.assertEqual(len(model.log), 3)
        self.assertEqual(model.log[0][1], [answers.TOOL])
        self.assertEqual(model.log[0][2], {"tool_choice": "required"})
        self.assertEqual(model.log[-1][1], [])
        payload = json.loads(model.log[-1][0][-1]["content"])
        self.assertEqual(payload["查询结果"][0]["rows"], [[1]])
        self.assertEqual(payload["截至"], newer.through)

    async def test_failure_is_not_a_guessed_result(self):
        model = FakeModel("DELETE FROM games", "DROP TABLE power")
        answer = await answers.ask(
            model, "问题", {}, answers.Snapshot(fixture()), [], answers.ignore
        )
        self.assertFalse(answer["queried"])
        self.assertEqual(len(model.log), 2)

    async def test_concurrent_refreshes_coalesce(self):
        reader = Mock()
        reader.query.return_value = fixture()
        reader.powers.return_value = {}
        pool = Views()
        role = Mock(binding="scope")
        with (
            patch(
                "glorybond.features.game.annual_cache.load_projection",
                return_value=None,
            ),
            patch("glorybond.features.game.annual_cache.save_projection"),
        ):
            view = pool.open(Mock(), role, lambda: reader)
            results = await asyncio.gather(view.get(), view.get(), view.get())
            self.assertTrue(all(v is results[0] for v in results))
            reader.query.assert_called_once()
            reader.latest.return_value = (1, 2)
            view.loaded -= 20
            view.checked -= 20
            await asyncio.gather(view.get(), view.get(True))
            self.assertEqual(reader.query.call_count, 2)

"""Battle links and archived reviews keep the existing discovery/SQL boundary."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from agent_runtime import Principal, RunRequest, ToolRegistry
from agent_runtime.models import ToolContext
from agent_runtime.tools.executor import execute
from sqlglot import parse_one

from glorybond.agent import remote_worker as worker
from glorybond.agent.capabilities import Capabilities, load_catalogs
from glorybond.agent.tools.application import register_application_tools
from glorybond.features.game.battle_lists import selected_battles, pack_battle_list
from glorybond.storage.files import publish_web_battle_list
from tests.test_agent_runtime import call
from tests.test_agent_extra_players import ExtraPlayerSQLTests, CATALOG

ROOT = Path(__file__).parents[1]


class BattleToolsTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_are_deferred_authorized_and_keep_trusted_clock(self):
        bridge = SimpleNamespace(call=AsyncMock(return_value={"ok": True, "url": "https://hok.example/query?key=123"}))
        registry = ToolRegistry()
        register_application_tools(registry, service=Capabilities(bridge), catalogs=load_catalogs(ROOT / "resources/agent"))
        ctx = ToolContext(RunRequest("查战绩", "s", Principal("u", frozenset({"game.read"})),
            metadata={"message_timestamp": 1800000000}), AsyncMock())
        ctx.disclosed.update(registry.initial_names(ctx))
        self.assertNotIn("create_battle_list", ctx.disclosed)
        discovery = await execute(registry, call("discover_tools", {"categories": ["game_data"]}), ctx)
        self.assertNotIn("read_battle_analysis", ctx.disclosed)
        self.assertNotIn("read_battle_analysis", json.dumps(discovery.data))
        result = await execute(registry, call("create_battle_list", {"title": "战绩",
            "query": {"sql": "SELECT player_key, game_seq FROM hok.chat_player_battles"}}), ctx)
        self.assertTrue(result.ok)
        self.assertEqual(bridge.call.call_args.args, ("create_battle_list",))
        self.assertEqual(bridge.call.call_args.kwargs["as_of"], 1800000000)
        self.assertEqual(bridge.call.call_args.kwargs["scope"]["mode"], "official")
        bridge.call.reset_mock()
        # A stale conversation cannot reactivate a removed tool by retaining
        # its old disclosure. QQ and Web share this registry/executor.
        ctx.disclosed.add("read_battle_analysis")
        for _ in range(2):
            result = await execute(registry, call("read_battle_analysis", {"game_seq": "123"}), ctx)
            self.assertFalse(result.ok)
        bridge.call.assert_not_awaited()
        denied = ToolContext(RunRequest("x", "s", Principal("u")), AsyncMock())
        denied.disclosed.update(ctx.disclosed)
        for name, args in [("read_battle_analysis", {"game_seq": "123"}),
                           ("create_battle_list", {"title": "x", "query": {"sql": "SELECT 1"}})]:
            self.assertFalse((await execute(registry, call(name, args), denied)).ok)

    async def test_removed_review_rpc_cannot_read_archive(self):
        with patch.dict(worker.CONTEXT, {"store": object()}), patch.object(worker, "read_battle_analysis") as read:
            with self.assertRaisesRegex(ValueError, "未知适配器操作"):
                worker.dispatch({"op": "read_battle_analysis", "game_seq": "123",
                                 "principal": {"scopes": ["game.read"]}})
            read.assert_not_called()


class BattleListTests(unittest.TestCase):
    def test_selection_rejects_summaries_and_preserves_exact_order_and_perspectives(self):
        rows = [{"player_key": "a", "game_seq": "9223372036854775806"},
                {"player_key": "b", "game_seq": "9223372036854775806"},
                {"player_key": "a", "game_seq": "9223372036854775806"}]
        self.assertEqual(selected_battles(rows, ["game_seq", "player_key"]),
                         [("a", 9223372036854775806), ("b", 9223372036854775806)])
        for seq in (True, 1.5, "1.0", "0", "9223372036854775808"):
            with self.assertRaises(ValueError):
                selected_battles([{"player_key": "a", "game_seq": seq}], ["player_key", "game_seq"])
        with self.assertRaises(ValueError):
            selected_battles([], ["games"])

    def test_projection_cannot_publish_model_values_or_private_payload_and_keeps_nulls(self):
        row = dict(player_key="a", game_seq=-123, role_id=42, params={"pvptype": 5, "secret": "PRIVATE"},
                   battle_payload={"token": "PRIVATE"}, detail_saved=True, game_grade=None, result=None,
                   nickname="<玩家>", record_source="battle_participant")
        result = pack_battle_list([("a", -123)], [row])[0]
        self.assertEqual(result["GameSeq"], "-123")
        self.assertEqual(result["roleId"], "42")
        self.assertIsNone(result["Result"])
        self.assertIsNone(result["GameGrade"])
        self.assertTrue(result["DetailAvailable"])
        self.assertNotIn("PRIVATE", json.dumps(result))
        with self.assertRaisesRegex(ValueError, "无法.*核实"):
            pack_battle_list([("b", -123)], [row])

    def test_publisher_uses_existing_route_payload_fixed_ttl_and_removes_failed_file(self):
        store = SimpleNamespace(set=lambda *args, **kwargs: saved.append((args, kwargs)))
        saved = []
        with tempfile.TemporaryDirectory() as tmp:
            result = publish_web_battle_list([{"GameSeq": "123"}], {"Description": "示例"},
                store=store, directory=tmp, server_domain="example.com", ttl=86400)
            self.assertTrue(result["url"].startswith("https://hok.example.com/query?key="))
            args, options = saved[0]
            payload = json.loads(args[1])
            self.assertEqual(options, {"ex": 86400})
            self.assertEqual(payload["caller"]["Description"], "示例")
            self.assertEqual(json.loads((Path(tmp) / "temp_files" / (payload["filename"] + ".json")).read_text()), [{"GameSeq": "123"}])
            with patch.object(store, "set", side_effect=ConnectionError), self.assertRaises(ConnectionError):
                publish_web_battle_list([], {}, store=store, directory=tmp, server_domain="example.com", ttl=86400)
            self.assertEqual(len(list((Path(tmp) / "temp_files").glob("*.json"))), 1)

    def test_worker_rejects_unauthorized_or_raw_sql_before_database_and_does_not_publish(self):
        with patch.object(worker, "db_connection") as connect:
            with self.assertRaises(PermissionError):
                worker.create_battle_list({"principal": {}})
            with self.assertRaises(PermissionError):
                worker.read_battle_analysis({"principal": {}})
            with patch.dict(worker.CONTEXT, {"catalogs": {"hok_sql": CATALOG},
                    "validation": __import__("glorybond.agent.tools.sql_validation", fromlist=["_"]).__dict__}, clear=True):
                with self.assertRaises(ValueError):
                    worker.create_battle_list({"principal": {"scopes": ["game.read"]}, "title": "test",
                        "query": {"sql": "SELECT game_seq FROM hok.battle_records"}})
            connect.assert_not_called()

    def test_internal_hydration_uses_scoped_semantics_and_extra_player_identity(self):
        fixture = ExtraPlayerSQLTests("runTest")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)

        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def execute(self, sql):
                self.cursor = fixture.db.execute(parse_one(sql, read="postgres").sql(dialect="sqlite"))
            def fetchall(self):
                rows = [dict(row) for row in self.cursor.fetchall()]
                for row in rows:
                    if isinstance(row.get("params"), str): row["params"] = json.loads(row["params"])
                return rows

        conn = SimpleNamespace(cursor=Cursor)
        scope = worker.CONTEXT["validation"]["normalize_game_scope"]({})
        result = worker.battle_list_rows(conn, [{"player_key": "extra", "game_seq": 1},
            {"player_key": "main", "game_seq": 1}], ["player_key", "game_seq"], scope, fixture.bindings)
        self.assertEqual([row["roleId"] for row in result], ["103", "101"])
        self.assertEqual([row["HeroName"] for row in result], ["额外成员英雄", "主成员英雄"])
        self.assertEqual(result[0]["RecordSource"], "battle_participant")
        with self.assertRaisesRegex(ValueError, "核实"):
            worker.battle_list_rows(conn, [{"player_key": "extra", "game_seq": 5}],
                                   ["player_key", "game_seq"], scope, fixture.bindings)


if __name__ == "__main__":
    unittest.main()

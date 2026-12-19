"""Shared and invitation-only 2026 reports, using only generated examples."""

import dataclasses
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.templating import Jinja2Templates
from fastapi.testclient import TestClient

from glorybond.apps.qq.handlers import annual as delivery
from glorybond.apps.web import annual as web
from glorybond.apps.web import database
from glorybond.apps.web.runtime_config import RUNTIME
from glorybond.storage import annual_reports as reports
from tests.test_annual_questions import FakeModel, call, fixture
from tools.maintenance.build_annual_reports import hero_voice, report_shell


class BattleLookupTests(unittest.TestCase):
    def test_report_frames_can_navigate_within_the_activity_directory(self):
        link = reports.share_url("https://example.invalid", "example")
        shell = report_shell(link)
        self.assertIn("frame-src https://example.invalid/2026-report/;", shell)
        self.assertNotIn("<base ", shell)
        self.assertNotIn("frame-src", report_shell(""))
        with self.assertRaises(ValueError):
            report_shell("https://example.invalid/other/?key=example")

    def test_lookup_requires_one_match_and_uses_indexed_end_minute(self):
        with patch.object(database, "_connect") as connect:
            execute = connect.return_value.__enter__.return_value.execute
            for items, result in (([], None), ([123], 123), ([1, 2], None)):
                execute.return_value.fetchall.return_value = [
                    {"game_seq": key} for key in items
                ]
                self.assertEqual(database.battle_at("db", 53, 73, 1230, 550), result)
                sql, params = execute.call_args.args
                self.assertIn("p.user_id = %s AND p.role_id = %s", sql)
                self.assertEqual(params, (1780, 1840, 550, 53, 73))


class HeroVoiceTests(unittest.TestCase):
    def test_only_the_most_played_hero_can_supply_the_voice_and_caption(self):
        heroes = [{"icon": "12", "name": "甲"}, {"icon": "23", "name": "乙"}]
        data = {"sections": [{}, {"rows": heroes}], "quote": {"hero": "乙"}}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            folder = source / "sound/voice"
            folder.mkdir(parents=True)
            self.assertIsNone(hero_voice(data, source))
            raw = b"example"
            index = folder / "index.json"
            caption = {"hero": "甲", "line": "好久不见。"}
            entry = {**caption, "sha256": hashlib.sha256(raw).hexdigest()}
            index.write_text(json.dumps({"23": {**entry, "hero": "乙"}}))
            self.assertIsNone(hero_voice(data, source))
            index.write_text(json.dumps({"12": entry}))
            (folder / "12.mp3").write_bytes(raw)
            self.assertEqual(hero_voice(data, source), (caption, raw))
            self.assertEqual(data["quote"]["hero"], "乙")
            (folder / "12.mp3").write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "素材清单"):
                hero_voice(data, source)
            index.write_text(json.dumps({"12": {**entry, "hero": "乙"}}))
            with self.assertRaisesRegex(ValueError, "本命英雄"):
                hero_voice(data, source)


class Tickets:
    def __init__(self):
        self.rows = {}
        self.requests = 0

    def get(self, key):
        return self.rows.get(key)

    def set(self, key, value, *, ex, nx):
        if nx and key in self.rows:
            return False
        self.rows[key] = value.encode()
        self.expiry = ex
        return True

    def pipeline(self, *, transaction):
        class Pipe:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def incr(self, key):
                return self

            def expire(self, key, ttl):
                return self

            def execute(inner):
                self.requests += 1
                return self.requests, True

        return Pipe()


class Example:
    def setup_example(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Tickets()
        self.players = {}
        self.directory = self.root / "annual" / "2026"
        (self.directory / "pages").mkdir(parents=True)
        (self.directory / "assets").mkdir()
        self.raw = b"example-image"
        self.name = reports.digest(self.raw) + ".webp"
        (self.directory / "assets" / self.name).write_bytes(self.raw)
        pages = {}
        for i in range(5):
            player = {
                "nickname": "测试" + str(i),
                "user_id": 51 + i,
                "role_id": 71 + i,
                "aliases": [],
                "qq_id": None if i == 4 else 10 + i // 2,
                "personal_report": True,
                "ai_chat": i != 3,
                "ranking": True,
                "online": True,
                "daily_export": True,
            }
            self.players[str(i)] = player
            if not player["ai_chat"]:
                continue
            tag = reports.role_id(player)
            quote = {"hero": "甲", "line": "测试句。"}
            page = (
                '<script type="application/json" id="data">'
                + json.dumps(
                    {
                        "name": player["nickname"],
                        "quote": quote,
                        "battles": {"games": [["07.08 09:39", 0, 1009, 0]]},
                    },
                    ensure_ascii=False,
                )
                + "</script>"
            )
            raw = page.encode()
            (self.directory / "pages" / (tag + ".html")).write_bytes(raw)
            pages[tag] = {"sha256": reports.digest(raw), "quote": quote}
        self.manifest = {
            "version": 1,
            "year": 2026,
            "roster": reports.roster_hash(self.players),
            "profiles": pages,
            "enabled": True,
        }
        self.manifest_path = self.directory / "manifest.json"
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.bundle = reports.bundle(self.root, self.players)
        self.one = self.bundle.for_sender(self.players, 11)
        self.token = reports.issue(self.store, self.one)

    def auth(self, key=None):
        return {"Authorization": "Bearer " + (key or self.token)}

    def share_example(self):
        person = self.players.pop("2")
        self.players["example"] = person
        self.manifest["roster"] = reports.roster_hash(self.players)
        self.manifest["profiles"][reports.role_id(person)]["publicKey"] = "example"
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.bundle = reports.bundle(self.root, self.players)
        return self.bundle.public_role(self.players, "example")


class WebTests(Example, unittest.TestCase):
    def setUp(self):
        self.setup_example()
        config = self.root / "config.yaml"
        config.write_text("initial")
        runtime = dataclasses.replace(RUNTIME, data_dir=self.root, config_file=config)
        self.config = config
        self.enterContext(
            patch.object(
                web,
                "load_shared_config",
                return_value={"StaticVariables": {"players": self.players}},
            )
        )
        app = FastAPI()
        self.reader = Mock(heroes={"星辰", "焰火", "船长"})
        self.reader.query.return_value = fixture()
        self.reader.powers.return_value = {}
        self.model = FakeModel("SELECT count(*) FROM games")
        app.include_router(
            web.router(
                runtime,
                self.store,
                templates=Jinja2Templates(
                    directory=str(RUNTIME.app_root / "templates")
                ),
                battle_dsn="mock",
                reader=lambda *args: self.reader,
                model_factory=lambda: self.model,
            )
        )
        self.client = self.enterContext(
            TestClient(app, base_url="https://example.invalid")
        )

    def test_entry_is_generic_no_bearer_no_body(self):
        entry = self.client.get("/2026-report/")
        self.assertNotIn("测试2", entry.text)
        self.assertIn("location.hash", entry.text)
        self.assertEqual(entry.headers["referrer-policy"], "no-referrer")
        for name in ("content", "assets/" + self.name):
            self.assertEqual(self.client.get("/2026-report/" + name).status_code, 403)
        self.assertEqual(
            self.client.post("/2026-report/ask", json={"q": "战绩"}).status_code, 403
        )
        self.assertEqual(
            self.client.get("/2026-report/content?key=" + self.token).status_code, 403
        )
        self.assertEqual(
            self.client.get(
                "/2026-report/content",
                headers={**self.auth(), "origin": "https://thirdparty.invalid"},
            ).status_code,
            403,
        )
        self.assertFalse(self.reader.query.called)

    def test_annual_match_loads_original_template_and_database_endpoint(self):
        path = "/2026-report/battle?key=example&at=07080939"
        with patch.object(web, "battle_at", return_value=-987654321012345678) as lookup:
            self.assertEqual(self.client.get(path).status_code, 404)
            self.share_example()
            self.config.write_text("published")
            for bad in ("07080940", "00000000", "07080939/", "070809390", ".."):
                self.assertEqual(
                    self.client.get(path.replace("07080939", bad)).status_code, 404
                )
            lookup.assert_not_called()
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200)
            lookup.assert_called_once_with("mock", 53, 73, 1783474740, 1009)
            self.assertEqual(page.template.name, "CommonPages/BattleDetail.html")
            self.assertEqual(page.context["filename"], path + "&data=1")
            self.assertIn("window.location.assign('player?'", page.text)
            with patch(
                "glorybond.apps.web.utils.fetch_battle",
                return_value={"head": {"roleId": 73}},
            ) as read:
                payload = self.client.get(page.context["filename"])
                self.assertEqual(payload.json(), {"head": {"roleId": 73}})
                read.assert_called_once_with("-987654321012345678", 73)
                read.return_value = {"head": {"roleId": 74}}
                self.assertEqual(
                    self.client.get(page.context["filename"]).status_code, 404
                )
            self.assertIn("basicInfo.roleName", page.text)
            self.assertIn("battle:close", page.text)
            self.assertNotIn("battle:ask", page.text)
            self.assertEqual(page.context["gameSeq"], "-987654321012345678")
            self.assertEqual(
                page.context["annual_scope"], {"key": "example", "at": "07080939"}
            )
            self.assertIn("battleRequest('analyze', params)", page.text)
            self.assertNotIn(self.token, page.text)
            self.assertEqual(page.context["key"], "")
            self.assertNotIn("x-frame-options", page.headers)
            self.assertIn(
                "frame-ancestors 'self'", page.headers["content-security-policy"]
            )
            self.assertIn("no-store", page.headers["cache-control"])
            lookup.return_value = None
            missing = self.client.get(path)
            self.assertIn("这局没有完整战绩", missing.text)
            self.assertNotIn("/battle-data/", missing.text)
            self.players["example"]["personal_report"] = False
            self.config.write_text("disabled for match view")
            self.assertEqual(self.client.get(path).status_code, 404)
            self.assertEqual(lookup.call_count, 4)

    def test_player_list_reuses_template_and_limits_unpublished_players_to_shared_matches(
        self,
    ):
        self.share_example()
        self.config.write_text("published")
        seq = -987654321012345678
        row = {
            "game_seq": seq,
            "role_name": "另一位",
            "avatar": "",
            "ended": 1783475749,
            "duration": 1009,
            "mode": "排位赛五排",
            "game_type": 4,
            "hero_id": 12,
            "hero_name": "甲",
            "hero_icon": "",
            "won": False,
            "mvp": True,
            "kill_count": 5,
            "death_count": 4,
            "assist_count": 8,
            "game_grade": 7.2,
        }
        source = "/2026-report/player?key=example&at=07080939&player=72"
        selected = {"role_id": 72, "user_id": 52}
        with (
            patch.object(web, "battle_at", return_value=seq),
            patch.object(web, "annual_participant", return_value=selected) as member,
            patch.object(
                web,
                "annual_player_games",
                return_value=[row, dict(row, ended=row["ended"] + 60)],
            ) as archive,
        ):
            page = self.client.get(source)
            self.assertEqual(page.template.name, "CommonPages/SingleBattleList.html")
            self.assertEqual(page.context["key"], "")
            self.assertNotIn(self.token, page.text)
            member.assert_called_once_with("mock", seq, 72)
            data = self.client.get(page.context["data_url"]).json()
            self.assertEqual(archive.call_args.args[1]["role_id"], 73)
            self.assertEqual(data["profile"]["targetRoleId"], "72")
            (game,) = data["btlist"]["list"]
            self.assertEqual(game["gameSeq"], str(seq))
            self.assertEqual((game["gameresult"], game["losemvp"]), (2, 1))
            self.assertNotIn("user_id", game)
            view = dict(game["annualScope"], game=str(seq))
            detail = self.client.get("/2026-report/battle", params=view)
            self.assertEqual(detail.template.name, "CommonPages/BattleDetail.html")
            self.assertIn(f"view=72&data=1&game={seq}", detail.context["filename"])
            with patch(
                "glorybond.apps.web.utils.fetch_battle",
                return_value={"head": {"roleId": 72}},
            ) as read:
                self.assertEqual(
                    self.client.get(detail.context["filename"]).status_code, 200
                )
                read.assert_called_once_with(str(seq), 72)
            self.assertNotIn("battle:close", detail.text)
            self.assertEqual(
                self.client.get(
                    "/2026-report/battle", params=dict(view, game="123")
                ).status_code,
                404,
            )
            member.return_value = None
            self.assertEqual(self.client.get(source).status_code, 404)
            self.assertEqual(
                self.client.get("/2026-report/battle", params=view).status_code, 404
            )

    def test_player_with_a_public_report_uses_their_own_published_history(self):
        self.share_example()
        player = self.players.pop("1")
        self.players["peer"] = player
        self.manifest["roster"] = reports.roster_hash(self.players)
        self.manifest["profiles"][reports.role_id(player)]["publicKey"] = "peer"
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.config.write_text("published")
        with (
            patch.object(web, "battle_at", return_value=123),
            patch.object(
                web, "annual_participant", return_value={"role_id": 72, "user_id": 52}
            ),
            patch.object(web, "annual_player_games", return_value=[]) as archive,
        ):
            self.client.get(
                "/2026-report/player?key=example&at=07080939&player=72&data=1"
            )
            self.assertEqual(archive.call_args.args[1]["role_id"], 72)

    def test_actions_derive_perspective_and_delivery_on_server_only(self):
        self.share_example()
        self.config.write_text("published")
        seq = 9223372036854775806
        row = {
            "role_id": 73,
            "user_id": 53,
            "has_power": True,
            "params": {
                "pvptype": 5,
                "gameSvrId": 1,
                "relaySvrId": 2,
                "other": "secret",
            },
        }
        scope = {"key": "example", "at": "07080939", "game": str(seq)}
        headers = {"Origin": "https://example.invalid", "X-Annual-Action": "1"}
        self.store.lpush = Mock()
        self.store.sismember = Mock(return_value=False)
        self.store.sadd = Mock()

        def submit(operation, **overrides):
            return self.client.post(
                "/2026-report/battle/" + operation,
                json=dict(scope, **overrides),
                headers=headers,
            )

        with (
            patch.object(web, "battle_at", return_value=seq),
            patch.object(web, "annual_participant", return_value=row) as member,
        ):
            self.assertEqual(
                self.client.post("/2026-report/battle/share", json=scope).status_code,
                403,
            )
            self.assertEqual(submit("share", Special=True).status_code, 403)
            self.assertEqual(submit("analyze", game="1").status_code, 404)
            self.assertEqual(submit("analyze", at="07080935").status_code, 404)
            self.assertEqual(submit("arbitrary").status_code, 403)
            member.return_value = None
            self.assertEqual(submit("share", view="78").status_code, 404)
            member.return_value = row
            row["has_power"] = False
            self.assertEqual(submit("analyze").status_code, 409)
            self.store.lpush.assert_not_called()
            self.assertTrue(submit("share").json()["success"])
            member.assert_called_with("mock", seq, 73)
            key, value = self.store.lpush.call_args.args
            self.assertEqual(key, "hok:queue:battle:share")
            params = json.loads(value)
            self.assertEqual(
                params,
                {
                    "pvptype": 5,
                    "gameSvrId": 1,
                    "relaySvrId": 2,
                    "gameseq": str(seq),
                    "roleid": "73",
                    "archive_only": True,
                },
            )
            self.assertEqual(submit("share").status_code, 429)
            row["has_power"] = True
            self.assertTrue(submit("analyze").json()["success"])
            key, value = self.store.lpush.call_args.args
            self.assertEqual(key, "hok:queue:battle:analyze")
            self.assertEqual(
                json.loads(value),
                {"Special": False, "game_params": dict(params, Special=False)},
            )
            self.assertTrue(submit("like").json()["success"])
            self.store.sadd.assert_called_once_with("hok:battle:liked_ids", str(seq))
            self.players["example"]["personal_report"] = False
            self.config.write_text("revoked")
            self.assertEqual(submit("like").status_code, 404)
            self.assertEqual(self.store.lpush.call_count, 2)

    def test_share_accepts_only_selection_and_current_report_and_sends_once(self):
        self.manifest["profiles"][reports.role_id(self.players["2"])]["gameName"] = (
            "峡谷旅人"
        )
        role = self.share_example()
        self.config.write_text("published")
        headers = {
            "Authorization": "Annual example." + "a" * 32,
            "Origin": "https://example.invalid",
            "X-Annual-Action": "1",
        }
        state = {
            "edition": "1" * 24,
            "page": 12,
            "pick": 3,
            "detail": True,
            "mode": "quiz",
            "answers": [1, 0, 2],
            "feedback": "",
            "emphasis": False,
            "sound": True,
            "uncovered": False,
        }

        def post(body=state, auth=headers, path="/2026-report/share"):
            return self.client.post(path, json=body, headers=auth)

        with (
            patch.object(web.annual_share, "render", return_value=b"jpeg") as render,
            patch.object(reports, "enqueue_frame") as push,
        ):
            self.assertEqual(post().status_code, 403)
            (self.directory / "qq-ready").write_text(self.bundle.version)
            for bad in (
                {},
                {**headers, "Origin": "https://untrusted.invalid"},
                {**headers, "Authorization": ""},
                {**headers, "X-Annual-Action": ""},
                {**headers, "Sec-Fetch-Site": "cross-site"},
            ):
                self.assertEqual(post(auth=bad).status_code, 403)
            for fields in (
                {"image": "x"},
                {"url": "x"},
                {"group": 8},
                {"text": "custom"},
                {"page": 13},
                {"pick": -1},
                {"page": True},
                {"mode": "html"},
                {"answers": [4, 5]},
                {"answers": [0] * 25},
                {"answers": [True]},
                {"edition": "<script>"},
                {"detail": "true"},
            ):
                self.assertEqual(post({**state, **fields}).status_code, 400)
            self.assertEqual(post(path="/2026-report/share?group=8").status_code, 403)
            self.assertEqual(post({**state, "image": "x" * 1024}).status_code, 413)
            render.assert_not_called()
            push.assert_not_called()
            response = post()
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.json(), {"queued": True})
            self.assertIn("no-store", response.headers["cache-control"])
            self.assertEqual(render.call_args.args[1], role)
            self.assertEqual(render.call_args.args[2].model_dump(), state)
            push.assert_called_once_with(
                self.store, "hok:queue:battle:share", role, b"jpeg"
            )
            self.assertEqual(post().status_code, 429)
            self.assertEqual(post({**state, "pick": 4}).status_code, 429)
            render.assert_called_once()
            self.store.rows.clear()
            push.reset_mock()
            render.side_effect = TimeoutError()
            self.assertEqual(post().status_code, 503)
            self.store.rows.clear()

            def revoked(*args):
                self.config.write_text("new permissions")
                return b"jpeg"

            render.side_effect = revoked
            self.assertEqual(post().status_code, 409)
            push.assert_not_called()

    def test_short_link_requires_explicit_publication_and_current_role(self):
        role = self.share_example()
        path = "/2026-report/?key=example"
        previous = self.client.get("/2026-report?key=example", follow_redirects=False)
        self.assertEqual(previous.status_code, 308)
        self.assertEqual(previous.headers["location"], path)
        self.assertEqual(self.client.get("/2026-report").status_code, 404)
        for invalid in (
            "?key=2",
            "?key=0",
            "?key=other",
            "?key=example&key=other",
            "?key=example&user=0",
            "?key=EXAMPLE",
            "?key=../pages",
        ):
            self.assertEqual(
                self.client.get("/2026-report/" + invalid).status_code, 404
            )
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(reports.digest(page.content), role.sha256)
        self.assertIn("no-store", page.headers["cache-control"])
        self.assertIn("noindex", page.headers["x-robots-tag"])
        self.assertNotIn(self.token, page.text)
        self.assertEqual(
            self.client.get("/2026-report/assets/" + self.name).content, self.raw
        )
        self.assertEqual(
            self.client.get("/2026-report/content?key=example").status_code, 403
        )
        self.players["example"]["personal_report"] = False
        self.config.write_text("updated")
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_public_ai_is_scoped_rate_limited_and_respects_unpublishing(self):
        self.share_example()

        def ask(key="example", **extra):
            return self.client.post(
                "/2026-report/ask",
                headers={"Authorization": "Annual " + key + "." + "f" * 32, **extra},
                json={"q": "胜率", "scope": {"hero": "星辰"}},
            )

        self.assertEqual(ask(origin="https://other.invalid").status_code, 403)
        self.assertEqual(ask("other").status_code, 410)
        self.assertEqual(ask("0").status_code, 403)
        self.assertFalse(self.reader.query.called)
        result = ask()
        self.assertEqual(result.status_code, 200)
        self.assertTrue(json.loads(result.text.splitlines()[-1])["value"]["queried"])
        self.store.requests = 18
        self.assertEqual(ask().status_code, 429)
        self.manifest["enabled"] = False
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.assertEqual(ask().status_code, 410)
        self.assertEqual(self.client.get("/2026-report/?key=example").status_code, 404)

    def test_short_key_does_not_open_an_unpublished_role_or_another_role(self):
        role = self.share_example()
        self.manifest["profiles"][role.tag]["publicKey"] = "another"
        self.manifest_path.write_text(json.dumps(self.manifest))
        for key in ("example", "another"):
            self.assertEqual(
                self.client.get("/2026-report/?key=" + key).status_code, 404
            )
        self.manifest["profiles"][role.tag].pop("publicKey")
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.assertEqual(self.client.get("/2026-report/?key=example").status_code, 404)

    def test_page_asset_cache_range_and_expiry(self):
        self.assertEqual(self.store.expiry, 86400)
        self.assertNotIn(self.token, str(self.store.rows))
        result = self.client.get("/2026-report/content", headers=self.auth())
        self.assertEqual(result.status_code, 200)
        self.assertIn("测试2", result.text)
        self.assertIn("no-store", result.headers["cache-control"])
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        self.assertNotIn(self.token, result.text)
        url = "/2026-report/assets/" + self.name
        first = self.client.get(url)
        self.assertEqual(first.content, self.raw)
        self.assertIn("private", first.headers["cache-control"])
        self.assertEqual(
            self.client.get(
                url, headers={"If-None-Match": first.headers["etag"]}
            ).status_code,
            304,
        )
        self.assertEqual(
            self.client.head(url).headers["content-length"], str(len(self.raw))
        )
        for spec, expected in [
            ("0-3", self.raw[:4]),
            ("2-", self.raw[2:]),
            ("-2", self.raw[-2:]),
        ]:
            part = self.client.get(url, headers={"Range": "bytes=" + spec})
            self.assertEqual(part.status_code, 206)
            self.assertEqual(part.content, expected)
        self.assertEqual(
            self.client.get(url, headers={"Range": "bytes=30-53"}).status_code, 416
        )
        self.assertEqual(
            self.client.get("/2026-report/assets/manifest.json").status_code, 403
        )
        self.assertEqual(self.client.get("/2026-report/content").status_code, 403)
        self.store.rows.clear()
        self.assertEqual(
            self.client.get("/2026-report/content", headers=self.auth()).status_code,
            410,
        )

    def test_duplicate_owner_selects_only_permitted_roles(self):
        roles = self.bundle.for_sender(self.players, "10")
        self.assertEqual(len(roles), 2)
        self.assertFalse(self.bundle.for_sender(self.players, None))
        self.assertFalse(self.bundle.for_sender(self.players, "None"))
        key = reports.issue(self.store, roles)
        text = delivery.make_reply(roles, key, "example.invalid")
        self.assertEqual(text.count("测试句。"), 1)
        self.assertIn("选择角色", text)
        result = self.client.get("/2026-report/content", headers=self.auth(key))
        self.assertEqual(result.json(), {"roles": ["测试0", "测试1"]})
        self.assertEqual(
            self.client.post(
                "/2026-report/ask", headers=self.auth(key), json={"q": "胜率"}
            ).status_code,
            403,
        )
        for i in (0, 1):
            page = self.client.get(
                "/2026-report/content", headers=self.auth(key + "." + str(i))
            )
            self.assertIn("测试" + str(i), page.text)
            self.assertNotIn("测试2", page.text)
        self.assertEqual(
            self.client.get(
                "/2026-report/content", headers=self.auth(key + ".2")
            ).status_code,
            410,
        )

    def test_annual_only_grant_is_bound_to_one_release_role_and_flags(self):
        self.share_example()
        person = self.players["example"]
        person["personal_report"] = False
        entry = self.manifest["profiles"][reports.role_id(person)]
        path = "/2026-report/?key=example"
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.assertEqual(self.client.get(path).status_code, 404)
        entry["annualGrant"] = reports.annual_grant("example", person)
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.assertEqual(self.client.get(path).status_code, 200)
        release = reports.bundle(self.root, self.players)
        self.assertFalse(release.for_sender(self.players, person["qq_id"]))
        with self.assertRaises(PermissionError):
            reports.check_access("1", self.players["1"], entry["annualGrant"])
        person["personal_report"] = True
        self.config.write_text("updated")
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_revocation_role_switch_and_hidden_teammates(self):
        for field, value in (
            ("qq_id", 13),
            ("personal_report", False),
            ("ai_chat", False),
            ("user_id", 98),
        ):
            old = self.players["2"][field]
            self.players["2"][field] = value
            self.config.write_text(field)
            self.assertEqual(
                self.client.get(
                    "/2026-report/content", headers=self.auth()
                ).status_code,
                410,
            )
            self.players["2"][field] = old
        self.players["0"]["ai_chat"] = False
        self.config.write_text("other hidden")
        self.assertEqual(
            self.client.get("/2026-report/content", headers=self.auth()).status_code,
            410,
        )

    def test_tamper_and_close(self):
        page = self.directory / "pages" / (self.one[0].tag + ".html")
        page.write_text("wrong")
        self.assertEqual(
            self.client.get("/2026-report/content", headers=self.auth()).status_code,
            410,
        )
        self.manifest["enabled"] = False
        self.manifest_path.write_text(json.dumps(self.manifest))
        self.assertEqual(
            self.client.get("/2026-report/content", headers=self.auth()).status_code,
            410,
        )
        self.assertEqual(
            self.client.post(
                "/2026-report/ask", json={"q": "战绩"}, headers=self.auth()
            ).status_code,
            410,
        )

    def test_stream_model_uses_narrow_personal_tables(self):
        client = self.client
        body = {"q": "胜率", "scope": {"hero": "星辰", "mate": "同伴"}}
        resp = client.post("/2026-report/ask", headers=self.auth(), json=body)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["x-accel-buffering"], "no")
        events = [json.loads(line) for line in resp.text.splitlines()]
        self.assertEqual(events[-1]["kind"], "done")
        self.assertTrue(events[-1]["value"]["queried"])
        self.assertEqual(
            "".join(e["value"] for e in events if e["kind"] == "delta"),
            events[-1]["value"]["text"],
        )
        self.assertNotIn(self.token, str(self.model.log))
        self.assertNotIn("焰火", str(self.model.log))
        self.assertEqual(
            json.loads(self.model.log[-1][0][-1]["content"])["查询结果"][0]["rows"],
            [[1]],
        )
        self.assertEqual(
            client.post(
                "/2026-report/ask", json={**body, "q": "?" * 3000}, headers=self.auth()
            ).status_code,
            413,
        )
        self.assertEqual(
            client.post(
                "/2026-report/ask", json={**body, "player": "3"}, headers=self.auth()
            ).status_code,
            400,
        )
        self.store.requests = 18
        self.assertEqual(
            client.post("/2026-report/ask", json=body, headers=self.auth()).status_code,
            429,
        )


class DeliveryTests(Example, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.setup_example()
        self.key = ("99", "group", "888", "11", "123")
        self.request = {
            "group_id": "888",
            "user_id": "11",
            "user_text": "给我看看年度回顾",
        }
        self.model = AsyncMock()
        self.model.complete.return_value = call("open_annual_report")

    def test_single_shared_role_has_one_stable_link_without_a_ticket(self):
        role = self.share_example()
        reply = delivery.make_reply([role], "", "example.invalid")
        self.assertEqual(
            reply.splitlines()[-1],
            "https://hok.example.invalid/2026-report/?key=example",
        )
        self.assertIn(role.line, reply)
        self.assertNotIn("#", reply)
        with self.assertRaises(ValueError):
            reports.share_url("https://example.invalid", "a&key=b")
        with self.assertRaises(ValueError):
            reports.share_url("https://example.invalid/path", "example")

    async def test_model_decides_and_cannot_change_target(self):
        self.assertTrue(await delivery.wants_report("今年的年度战报", self.model))
        self.assertEqual(self.model.complete.await_args.args[1], [delivery.TOOL])
        self.model.complete.return_value = call("open_annual_report", player="someone")
        self.assertFalse(await delivery.wants_report("发给别人", self.model))
        self.model.complete.return_value = {"message": {"content": "0"}}
        self.assertFalse(await delivery.wants_report("打了几局", self.model))
        self.assertFalse(
            delivery._eligible({**self.request, "quoted_message": {"text": "年报"}})
        )
        self.assertFalse(
            delivery._eligible({**self.request, "mentioned_user_ids": ["12"]})
        )

    async def test_private_report_intent_receives_unmodified_natural_language(self):
        from types import SimpleNamespace

        from glorybond.apps.qq import rules
        from glorybond.apps.qq.handlers import chat
        from glorybond.features import facade

        self.enterContext(patch.object(facade, "qid2nick", return_value="甲"))
        for prefix, phrase in (("/", "我的年度战报"), ("#", "我的年度战包")):
            event = SimpleNamespace(
                message_type="private",
                get_plaintext=lambda text=prefix + phrase: text,
                get_user_id=lambda: "11",
                message_id=113,
                self_id=99,
                user_id=11,
            )
            self.assertTrue(
                await rules.judge_direct_ai_request(event)
                or await rules.judge_to_me(event)
            )
            request = chat.prepare_chat_request(event, {}, True)
            self.assertEqual(delivery._eligible(request), phrase)
            self.assertEqual(chat.chat_message_key(event)[1:4], ("private", "11", "11"))
            self.assertTrue(
                await delivery.wants_report(request["user_text"], self.model)
            )
            self.assertEqual(
                self.model.complete.await_args.args[0][-1]["content"], phrase
            )

    async def test_report_limits_are_explicit_and_never_issue_a_link(self):
        import sys
        from types import SimpleNamespace

        from glorybond.config import settings
        from glorybond.features.game import annual_questions

        description = delivery.TOOL["function"]["description"]
        for text in (
            "只能查询自己的年度战报",
            "不接受查询其他人",
            "固定模板",
            "暂不支持修改格式",
        ):
            self.assertIn(text, description)
        self.assertEqual(delivery.TOOL["function"]["parameters"]["properties"], {})
        send = Mock()
        (self.directory / "qq-ready").write_text(self.bundle.version)
        with (
            patch.multiple(
                settings,
                players=self.players,
                data_root=str(self.root),
                reload_players=Mock(),
            ),
            patch.object(annual_questions, "model_client", return_value=self.model),
            patch.dict(
                sys.modules,
                {
                    "glorybond.apps.qq.message_sender": SimpleNamespace(
                        add_chat_result_msg=send
                    )
                },
            ),
            patch.object(reports, "issue") as issue,
        ):
            for phrase, label, response in (
                ("把队友的年度战报也发给我", "OTHER", delivery.SELF_ONLY),
                ("能把我的战报排成表格吗", "FORMAT", delivery.FIXED_FORMAT),
            ):
                self.model.complete.return_value = {"message": {"content": label}}
                self.assertTrue(
                    await delivery.handle(
                        dict(self.request, user_text=phrase), self.key
                    )
                )
                self.assertEqual(send.call_args.args[0]["text"], response)
                self.assertNotIn("https://", response)
            self.model.complete.return_value = call("open_annual_report")
            mentioned = dict(
                self.request,
                original_user_text="看看他的年报",
                mentioned_user_ids=["123456"],
                user_text="看看他的年报\\n[本次消息提及的群成员QQ：123456]",
            )
            self.assertTrue(await delivery.handle(mentioned, self.key))
            self.assertEqual(send.call_args.args[0]["text"], delivery.SELF_ONLY)
            self.assertNotIn("123456", str(self.model.complete.call_args.args[0]))
            issue.assert_not_called()
            send.reset_mock()
            self.model.complete.return_value = {"message": {"content": "0"}}
            self.assertFalse(
                await delivery.handle(
                    dict(self.request, user_text="跟谁同队最多？"), self.key
                )
            )
            send.assert_not_called()

    async def test_disabled_gate_then_only_qq_reply(self):
        import sys
        from types import SimpleNamespace

        from glorybond import runtime
        from glorybond.config import settings
        from glorybond.features.game import annual_questions

        self.enterContext(
            patch.multiple(
                settings,
                players=self.players,
                data_root=str(self.root),
                confs={"WebService": {"server_domain": "example.invalid"}},
                reload_players=Mock(),
            )
        )
        self.enterContext(patch.object(runtime, "redis_deamon", self.store))
        self.enterContext(
            patch.object(annual_questions, "model_client", return_value=self.model)
        )
        send = Mock()
        self.enterContext(
            patch.dict(
                sys.modules,
                {
                    "glorybond.apps.qq.message_sender": SimpleNamespace(
                        add_chat_result_msg=send
                    )
                },
            )
        )
        self.assertFalse(await delivery.handle(self.request, self.key))
        self.model.complete.assert_not_awaited()
        paused = self.directory / "qq-paused"
        paused.touch()
        with patch.object(reports, "issue") as issue:
            for marker in (None, self.bundle.version):
                if marker:
                    (self.directory / "qq-ready").write_text(marker)
                self.assertFalse(self.bundle.qq_ready())
                self.assertTrue(await delivery.handle(self.request, self.key))
                send.assert_called_once()
                self.assertEqual(send.call_args.args[0]["text"], "年度战报暂未开放。")
                self.assertFalse(send.call_args.args[0]["artifacts"])
                send.reset_mock()
            issue.assert_not_called()
        paused.unlink()
        self.assertTrue(self.bundle.qq_ready())
        self.assertTrue(await delivery.handle(self.request, self.key))
        send.assert_called_once()
        result = send.call_args.args[0]
        self.assertEqual(
            result["_automation_metadata"]["chat_message_key"], list(self.key)
        )
        self.assertEqual(
            send.call_args.kwargs["destination"],
            {"platform": "qq", "channel": "group", "recipient_id": "888"},
        )
        self.assertIn("测试句。", result["text"])
        self.assertEqual(result["text"].count("https://"), 1)
        token = result["text"].split("#")[-1]
        self.assertEqual(
            reports.resolve(self.store, self.bundle, self.players, token).role,
            self.one[0],
        )

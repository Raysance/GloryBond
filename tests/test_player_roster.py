"""Independent roster switches and role boundaries."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from tools.debugger import import_project_module

settings = import_project_module("glorybond.config.settings")
from glorybond.agent.tools.reference_data import ReferenceData
from glorybond.apps.web import runtime_config as web
from glorybond.config.players import FLAGS, FIELDS, ai_request, load_players, member_resolver
from glorybond.features import facade
from glorybond.features.game import online_status, player_report, user_helpers
from glorybond.storage import files


def roster_config():
    return {"players": {
        "one": dict(user_id=10, role_id=11, nickname="甲", aliases=["甲哥"], qq_id=42,
                    daily_export=True, ranking=True, online=True, ai_chat=True, personal_report=True),
        "alt": dict(user_id=10, role_id=12, nickname="甲小号", aliases=[], qq_id=None,
                    daily_export=False, ranking=False, online=False, ai_chat=True, personal_report=False),
    }, "sameuser": {"one": ["one", "alt"]}, "steam_userlist": {"one": 88}}


class PlayerRosterTests(unittest.TestCase):
    def setUp(self):
        self.rows = load_players(roster_config())
        self.enterContext(patch.object(settings, "players", self.rows))
        self.path = Path(self.enterContext(TemporaryDirectory())) / "config.yaml"
        self.path.write_text(yaml.safe_dump({"StaticVariables": roster_config(), "Other": {"keep": True}},
                                            allow_unicode=True, sort_keys=False))
        self.runtime = replace(web.RUNTIME, config_file=self.path)

    def test_independent_gates(self):
        for flag in FLAGS:
            self.assertEqual(settings.selected_players(self.rows, flag),
                             ["one", "alt"] if flag == "ai_chat" else ["one"])
        self.rows["one"]["ai_chat"] = False
        self.rows["alt"]["ranking"] = True
        self.assertEqual(settings.selected_players(self.rows, "ranking"), ["one", "alt"])
        token = ai_request.set(True)
        try:
            self.assertEqual(settings.selected_players(self.rows, "ranking"), ["alt"])
        finally:
            ai_request.reset(token)
        self.rows["other"] = dict(self.rows["one"])
        self.assertEqual(settings.selected_players(self.rows, "ranking"), ["one", "alt"])

    def test_atomic_admin_edit_preserves_ids_and_rejects_stale_or_invalid_writes(self):
        before = web.read_roster(self.runtime)
        row = dict(before["players"]["alt"], user_id="9007199254740993", online=True)
        changes = [{"op": "edit", "key": "alt", "data": row}]
        result = web.save_roster(before["revision"], changes, self.runtime)
        self.assertEqual(result["players"]["alt"], row)
        doc = yaml.safe_load(self.path.read_text())
        static = doc["StaticVariables"]
        self.assertFalse(static.keys() & set(FIELDS))
        self.assertEqual(static["players"]["alt"]["user_id"], 9007199254740993)
        self.assertEqual(static["steam_userlist"], {"one": 88})
        self.assertEqual(doc["Other"], {"keep": True})
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(web.StaleRoster):
            web.save_roster(before["revision"], changes, self.runtime)
        for invalid in ({"online": "false"}, {"nickname": "甲"}, {"user_id": 10, "role_id": 11},
                        {"role_id": 0}, {"qq_id": True}):
            changes[0]["data"] = {**row, **invalid}
            with self.assertRaises(ValueError):
                web.save_roster(result["revision"], changes, self.runtime)
            self.assertEqual(web.read_roster(self.runtime), result)
        removed = web.save_roster(result["revision"], [{"op": "delete", "key": "alt"}], self.runtime)
        self.assertNotIn("alt", removed["players"])
        output = web.save_roster(removed["revision"], [{"op": "add", "key": "alt", "data": row}], self.runtime)
        self.assertEqual(output["players"], result["players"])

    def test_hot_reload_preserves_existing_imported_dictionaries(self):
        maps = {field: {} for field in (*FIELDS, "players")}
        with patch.multiple(settings, **maps, config_path=self.path, _player_version=None):
            self.assertTrue(settings.reload_players())
            self.assertIs(maps["userlist"], settings.userlist)
            self.assertEqual(settings.userlist, {"one": 10, "alt": 10})
            self.assertFalse(settings.reload_players())
            before = web.read_roster(self.runtime)
            web.save_roster(before["revision"], [{"op": "delete", "key": "alt"}], self.runtime)
            self.assertTrue(settings.reload_players())
            self.assertEqual(maps["userlist"], {"one": 10})

    def test_member_identity_never_guesses_a_sibling(self):
        self.rows["alt"]["ai_chat"] = False
        resolve = member_resolver({"one": 10, "alt": 10}, {"one": 11, "alt": 12},
                                  lambda key: settings.player_enabled(key, "ai_chat"))
        self.assertEqual(resolve({"userId": "10", "roleId": 11}), "one")
        self.assertEqual(resolve({"roleId": 11}), "one")
        for entry in ({"userId": 10}, {"userId": 10, "roleId": 12},
                      {"roleId": 12}, {"userId": 20, "roleId": 11}, {}):
            self.assertIsNone(resolve(entry))

    def test_longer_names_and_disabled_reports_are_checked_before_storage(self):
        with patch.multiple(user_helpers, userlist={"one": 10, "one_": 10},
                            namenick={"one": "甲", "one_": "甲小号"}, nameref={"one": ["甲"]}):
            self.assertEqual(user_helpers.extract_name("#甲小号战绩"), "one_")
            self.assertEqual(user_helpers.extract_name("#one_战绩"), "one_")
            self.assertEqual(user_helpers.extract_name("#甲的战绩7-14"), "one")
        with patch.object(facade, "extract_name", return_value="alt"), patch.object(facade, "wzry_data") as live, \
             patch.object(player_report, "read_history_date") as read, patch.object(player_report.dmc, "LastSingleRequestTime", {}):
            for query in ("#甲小号战绩", "#甲小号昨天战绩", "#甲小号战绩1-7"):
                self.assertIn("未开启", player_report.single_process(query)[0])
            live.assert_not_called()
            read.assert_not_called()
            self.assertFalse(player_report.dmc.LastSingleRequestTime)

    def test_disabled_online_does_not_skip_steam(self):
        self.rows["one"]["online"] = False
        with patch.multiple(online_status, userlist={"one": 10, "alt": 10}, steam_userlist={"one": 88}), \
             patch.object(online_status, "_online_role") as role, \
             patch("glorybond.integrations.api.steam_api_user_status", return_value=None) as steam:
            online_status.online_process(use_client=False)
            role.assert_not_called()
            steam.assert_called_once()

    def test_hidden_player_does_not_reappear_via_steam_or_sameuser(self):
        values = {**roster_config(), "players": self.rows}
        self.rows["one"]["ai_chat"] = False
        manifest = json.loads(Path("resources/agent/reference_data/manifest.json").read_text())
        reference = ReferenceData(manifest, values, source="test")
        self.assertEqual(reference.game_identity_rows(), [{"player_key": "alt", "user_id": 10, "role_id": 12}])
        self.assertEqual([r["ai_chat"] for r in reference.game_scope()], [True, False])
        self.assertNotIn("one", json.dumps(reference.catalogs["players"]["records"]))

    def test_shared_account_archives_use_distinct_role_paths_and_validate_legacy(self):
        with patch.object(files, "data_root", str(self.path.parent)), patch.object(files, "userlist", {"one": 10, "alt": 10}):
            date = "2026-01-01"
            first, second = [Path(files.personal_history_path(date, 10, role)) for role in (11, 12)]
            self.assertNotEqual(first, second)
            self.assertEqual(files.classify_postgres_archive_path(first)["user_id"], "10")
            first.parent.mkdir(parents=True)
            legacy = Path(files.personal_history_path(date, 10))
            legacy.write_text(json.dumps({"profile": {"targetRoleId": 11}}))
            self.assertTrue(files._personal_archive(date, 10, 11))
            self.assertIsNone(files._personal_archive(date, 10, 12))
            legacy.write_text(json.dumps({"profile": {"userId": 10}}))
            self.assertIsNone(files._personal_archive(date, 10, 11))
            self.assertTrue(files._personal_archive(date, 10, 11, allow_unassigned=True))

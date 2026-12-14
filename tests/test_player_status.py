"""Camp player status uses one exact role without inventing login history."""
import json
import unittest
from unittest.mock import patch

from tools.debugger import import_project_module

STATUS = import_project_module("glorybond.features.game.online_status")
FACADE = import_project_module("glorybond.features.facade")


class PlayerStatusTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(STATUS, "data_root", "/unconfigured/camp"))
        for name, value in (("userlist", {"player": 1001}), ("roleidlist", {"player": 42})):
            patcher = patch.object(STATUS, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        request = patch.object(FACADE, "wzry_get_official")
        self.request = request.start()
        self.addCleanup(request.stop)

    def query(self, role):
        self.request.return_value = {"roleList": [role]}
        return FACADE.player_status_process("player")

    def test_matches_target_role_and_projects_only_status_fields_in_beijing_time(self):
        self.request.return_value = {"private": "account-secret", "roleList": [
            {"roleId": 99, "gameOnline": 0, "offlineTime": 1600000000},
            {"roleId": "42", "gameOnline": 2, "offlineTime": 1700000000, "private": "role-secret"},
        ]}
        with patch.object(STATUS, "current_epoch_seconds", return_value=1700003600):
            result = FACADE.player_status_process("player")
        self.request.assert_called_once_with(reqtype="profile", userid=1001, roleid=42)
        self.assertEqual(result["data"], {
            "player_key": "player", "source": "camp_profile", "role_found": True,
            "checked_at": "2023-11-15T07:13:20+08:00", "game_state": "playing",
            "last_offline_at": "2023-11-15T06:13:20+08:00", "last_offline_timestamp": 1700000000,
        })
        self.assertIn("游戏中", result["text"])
        self.assertIn("不提供上次登录时间", result["text"])
        self.assertNotIn("secret", json.dumps(result))
        self.assertNotIn("roleId", json.dumps(result))

    def test_online_offline_and_playing_states_keep_previous_offline_record(self):
        for code, state in ((0, "offline"), (1, "online"), (2, "playing")):
            with self.subTest(code=code):
                result = self.query({"roleId": 42, "gameOnline": code, "offlineTime": 1700000000})
                self.assertEqual(result["data"]["game_state"], state)
                self.assertEqual(result["data"]["last_offline_timestamp"], 1700000000)
                self.assertIn("上次离线记录不代表当前离线", result["text"])

    def test_missing_or_invalid_times_remain_unknown_without_losing_online_state(self):
        for value in (None, 0, -1, True, "1700000000", 1700000000.5, 1700000000000, 10**30, [], {}):
            with self.subTest(value=value):
                result = self.query({"roleId": 42, "gameOnline": 1, "offlineTime": value})
                self.assertEqual(result["data"]["game_state"], "online")
                self.assertIsNone(result["data"]["last_offline_at"])
                self.assertIsNone(result["data"]["last_offline_timestamp"])
                self.assertIn("未知/不可用", result["text"])
                self.assertNotIn("1970", result["text"])

    def test_missing_or_unrecognized_state_does_not_discard_valid_time(self):
        for value in (None, -1, 3, "1", True, False, [], {}):
            with self.subTest(value=value):
                result = self.query({"roleId": 42, "gameOnline": value, "offlineTime": 1700000000})
                self.assertEqual(result["data"]["game_state"], "unknown")
                self.assertEqual(result["data"]["last_offline_timestamp"], 1700000000)

    def test_missing_target_or_fields_never_uses_another_role(self):
        for roles in (None, [], {}, [None], [{"gameOnline": 1}],
                      [{"roleId": 99, "gameOnline": 1, "offlineTime": 1700000000}]):
            with self.subTest(roles=roles):
                self.request.return_value = {"roleList": roles}
                result = FACADE.player_status_process("player")
                self.assertFalse(result["data"]["role_found"])
                self.assertEqual(result["data"]["game_state"], "unknown")
                self.assertIsNone(result["data"]["last_offline_at"])
                self.assertIn("未返回目标角色", result["text"])
        result = self.query({"roleId": 42})
        self.assertTrue(result["data"]["role_found"])
        self.assertEqual(result["data"]["game_state"], "unknown")
        self.assertIsNone(result["data"]["last_offline_at"])

    def test_unknown_player_or_incomplete_binding_does_not_request(self):
        with self.assertRaisesRegex(ValueError, "未登记"):
            FACADE.player_status_process("unknown")
        for roles in ({}, {"player": None}, {"player": 0}):
            with patch.object(STATUS, "roleidlist", roles), self.assertRaisesRegex(ValueError, "未登记"):
                FACADE.player_status_process("player")
        self.request.assert_not_called()

    def test_request_failure_propagates_without_retry_or_fallback(self):
        self.request.side_effect = TimeoutError("offline")
        with self.assertRaises(TimeoutError):
            FACADE.player_status_process("player")
        self.request.assert_called_once_with(reqtype="profile", userid=1001, roleid=42)

    def test_malformed_profile_is_a_failure_not_offline(self):
        self.request.return_value = None
        with self.assertRaisesRegex(ValueError, "资料格式异常"):
            FACADE.player_status_process("player")


if __name__ == "__main__":
    unittest.main()

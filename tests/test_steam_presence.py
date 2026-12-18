"""Steam online enrichment uses synthetic Web API replies only."""

import json
import unittest
from unittest.mock import Mock, patch

from tools.debugger import import_project_module

STEAM = import_project_module("glorybond.integrations.steam")
API = import_project_module("glorybond.integrations.api")
ONLINE = import_project_module("glorybond.features.game.online_status")
VIEW = import_project_module("glorybond.rendering.gen_online_status")


def account(sid, app, **fields):
    body = "".join(f'\t"{key}"\t\t"{value}"\n' for key, value in fields.items())
    return {"public_data": {"steamid": sid}, "private_data": {
        "game_id": app, "rich_presence_kv": '"RP"\n{\n' + body + '}\n'}}


def response(**data):
    result = Mock()
    result.json.return_value = {"response": data}
    return result


class SteamPresenceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(STEAM, "_TOKEN_CACHE", {}))
        self.request = self.enterContext(patch.object(STEAM, "clash_request"))

    def test_visible_players_by_id_and_app_localized_with_one_dictionary_per_game(self):
        accounts = [
            account(22, 5, steam_display="#RUN", character="mage", Act="port", Level="3"),
            account("11", "5", steam_display="#Run", character="archer", Act="port", Level="4",
                    steam_player_group="private-code", steam_player_group_size=4, connect="private-link"),
        ]
        tokens = response(appid=5, token_lists=[
            {"language": "schinese", "tokens": [
                {"name": "#RUN", "value": "{#%Character%_title} · {#%Act%_title} 第%level%层"},
                {"name": "#archer_title", "value": "弓手"}, {"name": "#port_title", "value": "港口"}]},
            {"language": "english", "tokens": [
                {"name": "#RUN", "value": "Wrong language"}, {"name": "#Mage_title", "value": "Mage"}]},
        ])
        self.request.side_effect = [response(accounts=accounts), tokens, response(accounts=accounts)]
        for _ in range(2):
            result = STEAM.steam_api_rich_presence("secret", {"11": "5", "22": "5"})
            self.assertEqual(result["11"], dict(detail="弓手 · 港口 第4层", group="private-code", size=4))
            self.assertEqual(result["22"]["detail"], "Mage · 港口 第3层")
            self.assertNotIn("private-link", repr(result))
        first, second, _ = self.request.call_args_list
        self.assertEqual(first.args, ("GET", "https://api.steampowered.com/IPlayerService/GetPlayerLinkDetails/v1/"))
        self.assertEqual(json.loads(first.kwargs["params"]["input_json"]), {"steamids": ["11", "22"]})
        self.assertEqual(second.args, ("GET", "https://api.steampowered.com/ICommunityService/GetAppRichPresenceLocalization/v1/"))
        self.assertEqual(second.kwargs["params"], {"key": "secret", "appid": "5", "language": "schinese"})
        self.assertFalse(first.kwargs["allow_redirects"])
        self.assertNotIn("secret", repr(STEAM._TOKEN_CACHE))
        self.assertNotIn("private-code", repr(STEAM._TOKEN_CACHE))

    def test_private_changed_unrequested_and_malformed_results_are_ignored(self):
        hidden = account("1", 10, status="hidden")
        hidden["private_data"]["game_is_private"] = True
        self.request.return_value = response(accounts=[
            None, {}, hidden, account("2", 99, steam_display="#wrong"), account("99", 10, status="other"),
            {"public_data": {"steamid": "3"}, "private_data": {"game_id": "10", "rich_presence_kv": {}}},
            account("4", 10, **{"game:mode": "竞技", "game:map": "广场", "game:score": "3:2",
                                "steam_player_group": "0", "steam_player_group_size": "-1"})])
        result = STEAM.steam_api_rich_presence("secret", dict.fromkeys(["1", "2", "3", "4"], "10"))
        self.assertEqual(result, {"4": {"detail": "竞技 · 广场 · 3:2", "group": "", "size": None}})
        self.request.assert_called_once()

    def test_invalid_templates_and_sensitive_fields_never_render(self):
        for template in ("{#loop}", "{#missing}", "%password%", "%steam_player_group%", "%connect%",
                         "%steamid%", "%map%", "[CQ:at,qq=all]", "https://example.org", "{#bad"):
            with self.subTest(template=template):
                fields = {"steam_display": "#loop", "password": "private", "steam_player_group": "private",
                          "connect": "private", "steamid": "private", "map": "127.0.0.1:1234"}
                self.assertEqual(STEAM._presence_text(fields, {"#loop": template}), "")
        self.assertEqual(STEAM._presence_text({"status": "等待匹配"}, {}), "等待匹配")
        self.assertEqual(STEAM._presence_text({"steam_display": "#s", "game:mode": "ranked"},
            {"#s": "{#mode_%game:mode%}", "#mode_ranked": "排位赛"}), "排位赛")

    def test_failing_localization_preserves_group_and_failing_batch_does_not_log_url(self):
        self.request.side_effect = [
            response(accounts=[account(1, 10, steam_display="#ready", steam_player_group="abc",
                                       steam_player_group_size=2)]),
            TimeoutError("key=secret"), ValueError("key=secret")]
        with self.assertLogs(level="WARNING") as log:
            self.assertEqual(STEAM.steam_api_rich_presence("secret", {"1": "10"}),
                             {"1": dict(detail="", group="abc", size=2)})
            self.assertEqual(STEAM.steam_api_rich_presence("secret", {"1": "10"}), {})
        self.assertNotIn("secret", str(log.output))

    def test_empty_no_requests_and_bounded_batches(self):
        self.assertEqual(STEAM.steam_api_rich_presence("secret", {}), {})
        self.request.assert_not_called()
        self.request.return_value = response(accounts=[])
        STEAM.steam_api_rich_presence("secret", {str(i): "10" for i in range(1, 102)})
        self.assertEqual([len(json.loads(c.kwargs["params"]["input_json"])["steamids"])
                          for c in self.request.call_args_list], [100, 1])


class SteamOnlineTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(ONLINE, userlist={}, player_client_config={}, steam_userlist={},
                                         confs={"Steam": {"api_key": "test"}}))
        self.summary = self.enterContext(patch.object(API, "steam_api_user_status"))
        self.details = self.enterContext(patch.object(API, "steam_api_rich_presence"))
        self.image = self.enterContext(patch.object(ONLINE, "_online_image", return_value="image.png"))

    def test_group_order_total_unknowns_and_no_private_ids_in_image_or_text(self):
        ONLINE.steam_userlist.update(a=11, b="22", c=33, d=44, e=55, f=66, alias="11")
        def summary(key, sid):
            if sid == 55:
                return {"personastate": 1, "personaname": "空闲"}
            if sid == 66:
                return {"personastate": 0}
            return {"gameid": "2" if sid == "22" else "1", "gameextrainfo": "游戏",
                    "personaname": str(sid) + "号"}

        self.summary.side_effect = summary
        self.details.return_value = {
            "11": dict(detail="第一幕", group="private-group", size=4),
            "22": dict(detail="对战", group="private-group", size=4),
            "33": dict(detail="第三幕", group="", size=4),
            "44": dict(detail="第二幕", group="private-group", size=None),
        }
        reply = ONLINE.online_process(with_image=True)
        self.assertEqual(self.summary.call_count, 6)
        self.details.assert_called_once_with("test", {"11": "1", "22": "2", "33": "1", "44": "1"})
        rows = self.image.call_args.args[2]
        self.assertEqual([r["name"] for r in rows], ["11号", "44号", "22号", "33号", "空闲"])
        self.assertEqual([r["group_span"] for r in rows], [2, 0, 1, 1, 1])
        self.assertEqual(rows[1]["group_label"], "组内 4 人")
        self.assertNotIn("private-group", repr(rows) + reply["text"])
        self.assertIn("Steam 在线 5 人", reply["text"])
        self.assertIn("游戏  ·  组内 4 人\n   • 11号  第一幕\n   • 44号  第二幕", reply["text"])
        self.assertEqual(ONLINE.online_process(), (reply["text"], ""))
        self.assertFalse(reply["partial"])

        with patch.object(VIEW.ui.Card, "box", autospec=True) as box, patch.object(VIEW.ui.Card, "text", autospec=True) as text:
            card = VIEW.render([], [], rows, {}, platform_icons={}, checked="12:00")
        self.assertEqual(card.width, 800)
        lines = [call for call in box.call_args_list if call.args[5] == VIEW.BLUE]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].args[4], VIEW.ROW + 60)
        shown = [call.args[3] for call in text.call_args_list]
        self.assertIn("第一幕", shown)
        self.assertIn("组内 4 人", shown)

    def test_conflicting_or_incomplete_group_sizes_are_never_inferred(self):
        ONLINE.steam_userlist.update(a=11, b=22)
        self.summary.return_value = {"gameid": "1", "gameextrainfo": "游戏"}
        for sizes in ((1, 1), (2, 3), (None, None)):
            self.details.return_value = {sid: dict(group="g", size=n) for sid, n in zip(("11", "22"), sizes)}
            text, _ = ONLINE.online_process()
            self.assertIn("同组", text)
            self.assertNotIn("组内", text)

    def test_idle_and_invisible_players_skip_details_and_timeout_keeps_legacy_reply(self):
        ONLINE.steam_userlist.update(a=11)
        self.summary.return_value = {"personastate": 1}
        self.assertIn("a  在线", ONLINE.online_process()[0])
        self.summary.return_value = {}
        self.assertIn("无人在线", ONLINE.online_process()[0])
        self.details.assert_not_called()
        self.summary.return_value = {"gameid": "1", "gameextrainfo": "游戏"}
        self.details.side_effect = TimeoutError("secret")
        with self.assertLogs(level="WARNING") as log:
            reply = ONLINE.online_process(with_image=True)
        self.assertNotIn("secret", str(log.output) + repr(reply))
        self.assertIn("a  游戏", reply["text"])
        self.assertFalse(reply["partial"])
        self.assertEqual(reply["error_report"], "")


if __name__ == "__main__":
    unittest.main()

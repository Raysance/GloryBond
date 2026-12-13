import unittest

from tools.debugger import import_project_module


REPORTS = import_project_module("glorybond.apps.qq.handlers.player_reports")
ZFUNC = import_project_module("glorybond.features.facade")


class FakeEvent:
    def __init__(self, text, *, group_id=None):
        self.text = text
        if group_id is not None:
            self.group_id = group_id

    def get_plaintext(self):
        return self.text

    def get_user_id(self):
        return "1001"


class PlayerReportEventTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.originals = {
            "online": ZFUNC.online_process,
            "nick": ZFUNC.qid2nick,
            "greeting": ZFUNC.generate_greeting,
            "rank": ZFUNC.rnk_process,
            "single": ZFUNC.single_process,
            "detail": ZFUNC.btldetail_process,
            "view": ZFUNC.view_process,
        }

    def tearDown(self):
        ZFUNC.online_process = self.originals["online"]
        ZFUNC.qid2nick = self.originals["nick"]
        ZFUNC.generate_greeting = self.originals["greeting"]
        ZFUNC.rnk_process = self.originals["rank"]
        ZFUNC.single_process = self.originals["single"]
        ZFUNC.btldetail_process = self.originals["detail"]
        ZFUNC.view_process = self.originals["view"]

    async def test_online_normalizes_legacy_text_and_tuple_results(self):
        ZFUNC.online_process = lambda **kwargs: "在线正文"
        self.assertEqual(
            await REPORTS.online_reply(),
            {"text": "在线正文", "error_report": ""},
        )
        ZFUNC.online_process = lambda **kwargs: ("在线正文", "错误汇总")
        self.assertEqual(
            await REPORTS.online_reply(),
            {"text": "在线正文", "error_report": "错误汇总"},
        )

    async def test_online_requests_a_single_image_with_text_as_fallback(self):
        result = {"text": "在线正文", "image_path": "/tmp/online.png", "error_report": "错误汇总"}
        calls = []
        ZFUNC.online_process = lambda **kwargs: calls.append(kwargs) or result
        self.assertEqual(await REPORTS.online_reply(), result)
        self.assertEqual(calls, [{"with_image": True}])

    async def test_ranking_returns_image_without_greeting(self):
        calls = []
        ZFUNC.qid2nick = lambda user_id: "Alice"
        ZFUNC.generate_greeting = lambda: "晚上好"
        ZFUNC.rnk_process = lambda **kwargs: calls.append(kwargs) or {
            "text": "", "image_path": "/tmp/rank.png", "error_report": "错误汇总"}

        result = await REPORTS.ranking_reply(FakeEvent("#排行", group_id=123))

        self.assertEqual(result["text"], "")
        self.assertEqual(result["image_path"], "/tmp/rank.png")
        self.assertEqual(result["error_report"], "错误汇总")
        self.assertEqual(result["group_id"], 123)
        self.assertTrue(calls[0]["debug"])
        self.assertTrue(calls[0]["show_zero"])

    async def test_single_summary_and_last_battle_keep_two_stage_contract(self):
        calls = []
        ZFUNC.qid2nick = lambda user_id: "Alice"
        ZFUNC.single_process = lambda message: [
            "单人正文",
            set(),
            False,
            {"gameseq": "1"},
            42,
        ]
        ZFUNC.btldetail_process = lambda **kwargs: calls.append(kwargs) or (
            "单局正文",
            "/tmp/battle.png",
            "排位赛",
        )

        summary = await REPORTS.single_summary_reply(
            FakeEvent("#我的战报", group_id=123)
        )
        battle = await REPORTS.single_last_battle_reply(summary)

        self.assertEqual(summary["text"], "单人正文")
        self.assertEqual(summary["battle_roleid"], 42)
        self.assertEqual(battle["text"], "单局正文")
        self.assertEqual(battle["poke_battle"], {"gameseq": "1", "roleid": 42})
        self.assertEqual(battle["image_path"], "/tmp/battle.png")
        self.assertFalse(calls[0]["strict_filter"])
        self.assertTrue(calls[0]["gen_image"])

    async def test_last_game_preserves_client_id_and_allows_entertainment(self):
        calls = []
        ZFUNC.btldetail_process = lambda **kwargs: calls.append(kwargs) or (
            "最后一局 共鸣之战", "/tmp/client.png", "共鸣之战")
        params = {"gameseq": "-9223372036854775806", "gameSvrId": "", "relaySvrId": "", "pvptype": 0}
        result = await REPORTS.single_last_battle_reply({"battle_params": params, "battle_roleid": 42})
        self.assertEqual(result["map_name"], "共鸣之战")
        self.assertEqual(calls, [{**params, "roleid": 42, "gen_image": True, "strict_filter": False}])
        self.assertIsNone(await REPORTS.single_last_battle_reply({"battle_params": None}))
        self.assertEqual(len(calls), 1)

    async def test_view_suffix_selects_explicit_or_default_days(self):
        calls = []
        ZFUNC.view_process = lambda **kwargs: calls.append(kwargs) or "视图"

        await REPORTS.battle_view_reply(FakeEvent("#查看-30天"))
        await REPORTS.battle_view_reply(FakeEvent("#查看"))

        self.assertEqual(calls[0]["time_gap"], 30)
        self.assertEqual(calls[1]["time_gap"], REPORTS.analyze_time_gap)


if __name__ == "__main__":
    unittest.main()

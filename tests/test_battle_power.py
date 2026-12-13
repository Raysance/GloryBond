import json
import unittest
from unittest.mock import patch

from tools.debugger import import_project_module


BATTLE_POWER = import_project_module("glorybond.features.game.battle_power")
POWER_CARD = import_project_module("glorybond.rendering.gen_battle_power")
ZFILE = import_project_module("glorybond.storage.files")
ZFUNC = import_project_module("glorybond.features.facade")


class FakeEvaluatorPool:
    def __init__(self):
        self.records = []
        self.trim_calls = []

    def rpush(self, key, value):
        self.records.append((key, value))

    def ltrim(self, key, start, end):
        self.trim_calls.append((key, start, end))


def _unauthorized_player(index, hero_name):
    return {
        "basicInfo": {
            "roleId": index,
            "userId": index + 100,
            "roleName": f"玩家{index}",
            "isGameAuth": False,
        },
        "heroBehavior": {
            "winNum": 0,
            "loseNum": 0,
            "avgScore": "0",
            "winRate": "0%",
        },
        "battleRecords": {
            "usedHero": {
                "heroName": hero_name,
                "heroIcon": f"https://example/{index}.png",
            },
            "position": index % 5,
        },
        "battleStats": {"fightPower": 0},
    }


class BattlePowerTests(unittest.TestCase):
    def test_highest_hero_includes_unranked_entries_outside_the_three_formula_samples(self):
        heroes = [
            {"basicInfo": {"title": "赵云", "heroFightPower": 6000},
             "honorTitle": {"rank": 13, "desc": {"full": "杭州市第13名"}}},
            {"basicInfo": {"title": "张飞", "heroFightPower": 8000},
             "honorTitle": {"rank": 7, "desc": {"full": "广东省第7名"}}},
            {"basicInfo": {"title": "关羽", "heroFightPower": 7000}},
            {"basicInfo": {"title": "李白", "heroFightPower": "12345"}, "honorTitle": None},
            {"basicInfo": {"title": "韩信", "heroFightPower": 12345}},
            {"basicInfo": {"title": "缺失", "heroFightPower": "nan"}}, None,
        ]
        result = BATTLE_POWER._hero_powers(heroes, "赵云", 6000)
        self.assertEqual(result["betterHeroPower"], 7000)
        self.assertEqual(result["maxHeroName"], "李白")
        self.assertEqual(result["maxHeroPower"], 12345)
        self.assertEqual(result["maxHeroTag"], "")
        self.assertIn("杭州市", result["heroTag"])
        titled = BATTLE_POWER._hero_powers(heroes[:2], "赵云", 6000)
        self.assertEqual(titled["maxHeroName"], "张飞")
        self.assertIn("广东省", titled["maxHeroTag"])
        self.assertNotIn("Top", titled["maxHeroTag"])
        missing = BATTLE_POWER._hero_powers([], "赵云", 6000)
        self.assertEqual(missing["betterHeroPower"], 6000)
        self.assertFalse(missing["maxHeroName"])

    def test_legacy_hero_is_labeled_as_titled_only_without_mutating_the_snapshot(self):
        old = {"isAuth": True, "side": "my", "heroName": "赵云", "heroAvatarUrl": "current",
               "maxHeroTag": "Top 12680\n广东省第23李白", "maxHeroPower": 12680}
        other = {"isAuth": True, "side": "op", "heroName": "李白", "heroAvatarUrl": "existing"}
        with (patch.object(ZFILE, "load_battle_report_images", return_value={}) as load,
              patch.object(POWER_CARD.ui.Card, "text", autospec=True) as text,
              patch.object(ZFILE, "save_battle_power_image")):
            BATTLE_POWER.BattlePowerHistory.image({"players": [old, other]})
        self.assertEqual(set(load.call_args.args[0]), {"current", "existing"})
        labels = [call.args[3] for call in text.call_args_list]
        self.assertIn("上榜最高战力", labels)
        self.assertIn("广东省第23名", labels)
        self.assertIn("12,680", labels)
        self.assertNotIn("Top", str(labels))
        self.assertNotIn("maxHeroName", old)
        self.assertEqual(old["maxHeroTag"], "Top 12680\n广东省第23李白")

    def test_hero_artwork_only_uses_known_names_and_authorized_players(self):
        players = [{"isAuth": True, "maxHeroName": "甲"}, {"isAuth": False, "maxHeroName": "乙"},
                   {"isAuth": True, "maxHeroName": "未知英雄"}]
        with patch.multiple(BATTLE_POWER, HeroList={"1": "甲", "2": "乙"},
                            player_client_config={"hero_avatar_url_template": "image/{hero_id}"}):
            first, hidden, unknown = BATTLE_POWER._report_players(players)
        self.assertEqual(first["maxHeroAvatarUrl"], "image/1")
        self.assertNotIn("maxHeroAvatarUrl", hidden)
        self.assertIsNone(unknown["maxHeroAvatarUrl"])
        self.assertNotIn("maxHeroAvatarUrl", players[0])

    def test_history_helpers_keep_message_stats_and_rounding_contract(self):
        payload = {
            "mySide": {"level": 12.3456, "tier": 6.789},
            "opSide": {"level": 10.111, "tier": 5.432},
            "matchup": {"winRate": 0.625, "sampleMatches": 16},
        }

        message = ZFUNC.BattlePowerHistory.message(payload)
        stats = ZFUNC.BattlePowerHistory.stats(payload)

        self.assertIn("实力天平倾斜度：2.23", message)
        self.assertIn("英雄对位胜率：62.5%（近30天，16局）", message)
        self.assertEqual(stats["my_side_level"], 12.3456)
        self.assertEqual(
            ZFUNC.BattlePowerHistory.rounded({"items": [1.23456]}),
            {"items": [1.235]},
        )
        self.assertEqual(
            ZFUNC.BattlePowerHistory.path("123"),
            ZFILE.battle_power_history_path("123"),
        )

    def test_redis_evaluator_write_stays_in_zfunc_facade(self):
        original_pool = ZFUNC.dmc.BtlAnalyzeEvaluatorPool
        original_limit = getattr(ZFUNC.dmc, "BtlAnalyzeEvaluatorMaxRecords", None)
        pool = FakeEvaluatorPool()
        ZFUNC.dmc.BtlAnalyzeEvaluatorPool = pool
        ZFUNC.dmc.BtlAnalyzeEvaluatorMaxRecords = 3
        try:
            ZFUNC.record_battle_evaluator({"gameseq": "123"})
        finally:
            ZFUNC.dmc.BtlAnalyzeEvaluatorPool = original_pool
            if original_limit is None:
                delattr(ZFUNC.dmc, "BtlAnalyzeEvaluatorMaxRecords")
            else:
                ZFUNC.dmc.BtlAnalyzeEvaluatorMaxRecords = original_limit

        self.assertEqual(json.loads(pool.records[0][1]), {"gameseq": "123"})
        self.assertEqual(pool.trim_calls[0][1:], (-3, -1))

    def test_spoiler_analysis_keeps_ten_player_output_without_api_fetches(self):
        red_roles = [_unauthorized_player(index, "赵云") for index in range(1, 6)]
        blue_roles = [_unauthorized_player(index, "韩信") for index in range(6, 11)]
        spoiler = {
            "head": {"gameResult": True, "acntCamp": 1},
            "redTeam": {"acntCamp": 1},
            "blueTeam": {"acntCamp": 2},
            "redRoles": red_roles,
            "blueRoles": blue_roles,
        }
        with (
            patch.object(ZFUNC, "hero_matchup_process", return_value={"winRate": None, "sampleMatches": 0}),
            patch.object(ZFUNC, "wzry_get_official", side_effect=AssertionError("unexpected official API call")),
            patch.object(ZFILE, "load_battle_report_images", return_value={}),
            patch.object(POWER_CARD, "render", wraps=POWER_CARD.render) as render,
            patch.object(ZFILE, "save_battle_power_image", return_value="prediction.png") as save,
            patch.object(ZFUNC.BattlePowerHistory, "save") as archive,
        ):
            text, image_path, stats, power_data = ZFUNC.coplayer_process(
                -1, -1, -1, -1, 1, spoiler, return_power_data=True, save_power_history=True,
            )
        self.assertIn("我方底蕴：unknown", text)
        self.assertEqual(image_path, "prediction.png")
        self.assertEqual(stats["my_side_level"], 0)
        self.assertEqual(len(power_data["players"]), 10)
        render.assert_called_once_with(power_data, {}, prediction=True)
        self.assertEqual(save.call_args.args[0].width, 1200)
        archive.assert_not_called()

    def test_process_reuses_saved_history_without_recomputing(self):
        history = ZFUNC.BattlePowerHistory
        originals = {
            "load": history.load,
            "saved_response": history.saved_response,
            "coplayer": ZFUNC.coplayer_process,
        }
        saved = {"GameSeq": "123", "players": []}
        history.load = staticmethod(lambda gameseq: saved)
        history.saved_response = staticmethod(
            lambda payload, gen_image, with_ai_analysis=False, *, gameseq, roleid: (
                payload["GameSeq"],
                gen_image,
                with_ai_analysis,
                gameseq,
                roleid,
            )
        )
        ZFUNC.coplayer_process = lambda *args, **kwargs: self.fail(
            "saved history should bypass recomputation"
        )
        try:
            result = ZFUNC.battle_power_process(
                1,
                2,
                "123",
                3,
                4,
                gen_image=False,
                with_ai_analysis=True,
            )
        finally:
            history.load = originals["load"]
            history.saved_response = originals["saved_response"]
            ZFUNC.coplayer_process = originals["coplayer"]

        self.assertEqual(result, ("123", False, True, "123", 4))

    def test_history_save_accepts_postgres_only_write_without_json_archive(self):
        history = ZFUNC.BattlePowerHistory
        originals = {
            "official": ZFUNC.check_btl_official,
            "writer": ZFILE.writerl,
            "db_exists": BATTLE_POWER.zdb.battle_power_exists,
            "file_exists": ZFILE.file_exist,
        }
        writes = []
        ZFUNC.check_btl_official = lambda _map_name: True
        ZFILE.writerl = lambda path, payload: writes.append((path, payload))
        BATTLE_POWER.zdb.battle_power_exists = lambda _gameseq: True
        ZFILE.file_exist = lambda _path: False
        try:
            saved_path = history.save(
                {
                    "GameSeq": "1790140310",
                    "mapName": "排位赛",
                    "mySide": {"level": 1.23456},
                }
            )
        finally:
            ZFUNC.check_btl_official = originals["official"]
            ZFILE.writerl = originals["writer"]
            BATTLE_POWER.zdb.battle_power_exists = originals["db_exists"]
            ZFILE.file_exist = originals["file_exists"]

        self.assertEqual(saved_path, ZFILE.battle_power_history_path("1790140310"))
        self.assertEqual(writes[0][1]["mySide"]["level"], 1.235)

    def test_pending_candidate_selects_latest_valid_unprocessed_battle(self):
        original_fetch = ZFUNC.fetch_history
        original_skip = ZFUNC.BattlePowerHistory.should_skip_candidate
        now = BATTLE_POWER.ztime.time_r()
        older = int(BATTLE_POWER.ztime.time_delta(now, -2).timestamp())
        newer = int(BATTLE_POWER.ztime.time_delta(now, -1).timestamp())
        ZFUNC.fetch_history = lambda **kwargs: (
            {
                "alice": [
                    {
                        "GameSeq": "old",
                        "GameTime_Timestamp": older,
                        "Params": {"gameSvrId": 1},
                    },
                    {
                        "GameSeq": "new",
                        "GameTime_Timestamp": newer,
                        "Params": {"gameSvrId": 2},
                    },
                ]
            },
            2,
        )
        ZFUNC.BattlePowerHistory.should_skip_candidate = staticmethod(
            lambda gameseq, excluded: gameseq in excluded
        )
        original_roleids = BATTLE_POWER.roleidlist
        BATTLE_POWER.roleidlist = {"alice": 1001}
        try:
            candidate = ZFUNC.find_pending_battle_power_candidate(
                days=7,
                excluded_gameseqs={"old"},
            )
        finally:
            ZFUNC.fetch_history = original_fetch
            ZFUNC.BattlePowerHistory.should_skip_candidate = original_skip
            BATTLE_POWER.roleidlist = original_roleids

        self.assertEqual(candidate["GameSeq"], "new")
        self.assertEqual(candidate["roleid"], 1001)


if __name__ == "__main__":
    unittest.main()

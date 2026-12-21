"""Camp lane badge translation and personal hero summaries, without live services."""
import unittest
from unittest.mock import MagicMock, patch

from tools.debugger import import_project_module

badges = import_project_module("glorybond.features.game.hero_medals")
stats = import_project_module("glorybond.features.game.hero_statistics")

BASE = "https://cdn.example.org/manage/custom_wzry_battledetail_tags/"
TOP = BASE + "4b4f396f8e6d18bdf8bf699b8c5d9be4.png"
GOLD = BASE + "c717aab51e99a4bfa9c6d2e024e97512.png"
SILVER = BASE + "a2c96893471637e5cf5c0a1e2c9829f3.png"
BRONZE = BASE + "c8a09fe55b4614d0307a6161f32ae479.png"


class MedalTests(unittest.TestCase):
    def test_all_lanes_and_ambiguous_legacy_silver(self):
        self.assertEqual(len(badges._BY_FILE), 20)
        for tier in ("顶级", "金牌", "银牌", "铜牌"):
            self.assertEqual(list(badges._BY_FILE.values()).count(tier), 5)
        for url, tier in [(TOP, "顶级"), (GOLD, "金牌"), (SILVER, "银牌"), (BRONZE, "铜牌")]:
            game = {"evaluateUrlV2": BASE + "silver_mage.png", "evaluateUrlV3": url + "?v=2#icon"}
            self.assertEqual(badges.battle_medal(game), tier)
        self.assertIsNone(badges.battle_medal({"evaluateUrlV2": "silver_mage.png"}))
        self.assertEqual(badges.battle_medal({"evaluateUrlV3": ""}), "")
        for value in (None, 1, [], "https://[oops", BASE + "new.png?" + TOP):
            self.assertIsNone(badges.medal_from_url(value))
        self.assertIsNone(badges.battle_medal({"clientOnly": True, "evaluateUrlV3": ""}))

    def test_single_hero_uses_only_matching_games_for_the_period(self):
        history = [{"HeroName": "小乔", "GameSeq": i} for i in range(1, 6)]
        history.append({"HeroName": "亚瑟", "GameSeq": 8})
        history[0]["Medal"] = "金牌"
        recent = [{"gameseq": "0002", "evaluateUrlV3": TOP, "HeroID1": "106"},
                  {"gameseq": "6", "evaluateUrlV3": BRONZE},
                  {"gameseq": "7", "evaluateUrlV3": "", "HeroID1": 106},
                  {"gameseq": "8", "evaluateUrlV3": GOLD, "HeroID1": 166}]
        response = {"heroInfo": {"goldCount": "77", "bestCount": "8"}, "zjList": recent,
                    "medalList": [{"UserMedalInfo": "某区第5小乔"}, {"UserMedalInfo": SILVER}]}
        with (patch.object(stats, "userlist", {"p": 11}), patch.object(stats, "roleidlist", {"p": 22}),
              patch.object(stats, "wzry_get_official", return_value=response) as official,
              patch.object(stats, "fetch_history", return_value=({"p": history}, 1)),
              patch.object(badges.database, "read_battle_evaluation_icons",
                           return_value={3: SILVER, 4: "", 5: BASE + "new.png"}) as read):
            text = stats.single_player_single_hero_process("p", 106, "小乔")
        official.assert_called_once_with(reqtype="herostatistics", userid=11, roleid=22, heroid=106)
        read.assert_called_once_with(11, 22, [3, 4, 5])
        self.assertIn("顶级×1  金牌×1  银牌×1  铜牌×0（已知4/5场）", text)
        self.assertIn("营地最近3场\n顶级×1  金牌×0  银牌×0  铜牌×1", text)
        self.assertIn("某区第5小乔", text)
        self.assertNotIn("https", text)
        self.assertNotIn("牌子×85", text)

    def test_no_history_still_shows_recent_badges_and_keeps_empty_separate_from_missing(self):
        with (patch.object(stats, "userlist", {"p": 11}), patch.object(stats, "roleidlist", {"p": 22}),
              patch.object(stats, "fetch_history", return_value=({}, 0)),
              patch.object(stats, "wzry_get_official", return_value={"zjList": [{"evaluateUrlV3": BRONZE}]})):
            text = stats.single_player_single_hero_process("p", 106, "小乔")
        self.assertIn("无对局记录", text)
        self.assertIn("营地最近1场", text)
        self.assertIn("铜牌×1", text)
        self.assertEqual(badges.medal_summary([None, None]), "")
        self.assertEqual(badges.medal_summary([""]), "顶级×0  金牌×0  银牌×0  铜牌×0")

    def test_leaderboard_report_and_both_text_paths_share_counts(self):
        games = [{"HeroName": "小乔", "Medal": "铜牌"}, {"HeroName": "小乔", "evaluateUrlV3": TOP},
                 {"HeroName": "亚瑟", "GameSeq": -1, "Source": "player_client", "evaluateUrlV3": ""}]
        with (patch.object(stats, "userlist", {"p": 11}), patch.object(stats, "roleidlist", {"p": 22}),
              patch.object(stats, "fetch_history", return_value=({"p": games}, 1)),
              patch.object(badges.database, "read_battle_evaluation_icons") as read,
              patch.object(stats, "wzry_get_official") as official):
            report = stats.single_player_mult_hero_process("p", as_report=True)
            text = stats.single_player_mult_hero_process("p")
        read.assert_not_called()
        official.assert_not_called()
        expected = "顶级×1  金牌×0  银牌×0  铜牌×1"
        self.assertEqual(report["sections"][0]["rows"][0]["medals"], expected)
        self.assertEqual(report["sections"][0]["rows"][1]["medals"], "")
        self.assertEqual(text.count(expected), 1)
        self.assertIn(expected, stats.hero_history_text(report))

    def test_archive_projection_matches_both_ids_and_limits_games(self):
        connection = MagicMock()
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [{"game_seq": 2, "icon": GOLD}, {"game_seq": 3, "icon": ""}]
        games = [{"GameSeq": 2}, {"GameSeq": "003"}, {"GameSeq": 4}, {"GameSeq": "bad"}]
        with patch.object(badges.database, "_connect", return_value=connection):
            self.assertEqual(badges.history_medals(games, 11, 22), ["金牌", "", None, None])
        sql, args = cursor.execute.call_args.args
        self.assertIn("b.user_id = %s AND b.role_id = %s AND b.game_seq = ANY", sql)
        self.assertIn("p.user_id = b.user_id AND p.role_id = b.role_id", sql)
        self.assertIn("s.snapshot_date = b.snapshot_date AND s.user_id = b.user_id", sql)
        self.assertIn("s.target_role_id = b.role_id", sql)
        self.assertEqual(args, (11, 22, [2, 3, 4]))
        with (patch.object(badges.database, "_connect", side_effect=RuntimeError("down")),
              self.assertLogs(level="WARNING")):
            self.assertEqual(badges.history_medals(games, 11, 22), [None] * 4)

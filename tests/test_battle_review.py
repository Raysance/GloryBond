"""Source-derived event semantics without private SDK fixtures or network calls."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from glorybond.features.game.battle_review import compact_battle_analysis
from glorybond.agent import remote_worker as worker


def report():
    return {"playBaseInfoArr": [dict(acntCamp=str(camp), inBattleObjID=str(obj), playID=str(100 + obj))
                               for camp, obj in [(1, 1), (1, 2), (2, 3)]],
        "matchInfo": [dict(playerId=str(100 + obj), heroName="英雄" + str(obj)) for obj in (1, 2, 3)],
        "keyEventArr": [{"eventType": "battle", "battle": {"fightId": "1", "startTime": "60000", "endTime": "70000",
            "joinMemInfo": [dict(camp=str(camp), objID=str(obj)) for camp, obj in [(1, 1), (1, 2), (2, 3)]],
            "killInfo": [{"camp": "2", "objID": "3", "killerCamp": "1", "killerObjID": "2", "time": "68000"}]},
            "battleDetail": [dict(camp=str(camp), objID=str(obj), hurtTotal=str(hurt), behurtTotal="10",
                therapicTotalExcludeSelf="0", hardctrlTotal=str(hard), softctrlTotal=str(soft), ultimateskillCnt=str(ult))
                for camp, obj, hurt, hard, soft, ult in [(1, 1, 30, 2, 0, 1), (1, 2, 70, 0, 6, 0), (2, 3, 10, 0, 0, 0)]]}],
        "extendEventArr": [], "ecoDistance": [10, -20, None], "camp1Gold": 100, "camp2Gold": 150,
        "reportData": {"playerPosInfo": ["PRIVATE_POSITIONS"], "skillUsedInfo": ["PRIVATE_SKILLS"]}}


class BattleReviewTests(unittest.TestCase):
    def test_each_fight_uses_own_camp_denominator_seconds_and_exact_kill_identity(self):
        data = report(); before = deepcopy(data)
        result = compact_battle_analysis(data)
        fight = result["teamfights"][0]
        self.assertEqual((fight["start"], fight["end"]), (60, 70))
        self.assertEqual(fight["kills"], [{"time": 68, "killer": "1:英雄2#2", "victim": "2:英雄3#3"}])
        self.assertEqual([p["damage_pct"] for p in fight["participants"]], [30, 70, 100])
        self.assertEqual([p["control_pct"] for p in fight["participants"]], [40, 60, None])
        self.assertTrue(all(p["healing_pct"] is None for p in fight["participants"]))
        self.assertEqual(fight["unavailable_shares"]["1"]["healing"], "zero_recorded_total")
        self.assertEqual([p["ultimate"] for p in fight["participants"]], ["recorded", "not_recorded", "not_recorded"])
        self.assertEqual(result["record_counts"], {"teamfights": 1, "towers": 0, "objectives": 0})
        self.assertEqual(result["players"]["1:英雄1#1"]["ultimate_recorded_fight_count"], 1)
        self.assertEqual(result["economy_diff"]["values"], [10, -20, None])
        self.assertEqual(result["economy_diff"]["final_difference"], -50)
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertEqual(data, before)

    def test_missing_measurement_does_not_create_a_zero_or_partial_denominator(self):
        data = report()
        del data["keyEventArr"][0]["battleDetail"][0]["hurtTotal"]
        data["keyEventArr"][0]["battleDetail"][1]["ultimateskillCnt"] = None
        rows = compact_battle_analysis(data)["teamfights"][0]["participants"]
        self.assertEqual([r["damage_pct"] for r in rows], [None, None, 100])
        self.assertEqual(rows[1]["ultimate"], "unknown")
        self.assertEqual(compact_battle_analysis(data)["teamfights"][0]["unavailable_shares"]["1"]["damage"], "missing_measurements")

    def test_target_transport_duplicates_merge_participants_without_inventing_killer(self):
        data = report()
        target = {"eventType": "dragontower", "dtData": {"dtType": "2", "dtID": "7", "dtCamp": "2",
            "killTime": "80000", "killerCamp": "1", "killerId": "99", "kills": [{"camp": "1", "killerId": "1"}]}}
        data["keyEventArr"].append(target)
        copy = deepcopy(target); copy["dtData"]["kills"] = [{"camp": "1", "killerId": "2"}]
        data["extendEventArr"] = [{"eventList": [copy]}]
        result = compact_battle_analysis(data)
        self.assertEqual(len(result["towers"]), 1)
        self.assertEqual(result["towers"][0]["target"], "下路一塔")
        self.assertEqual(result["towers"][0]["participants"], ["1:英雄1#1", "1:英雄2#2"])
        self.assertIsNone(result["towers"][0]["killer"])

    def test_saved_detail_supplies_display_names_by_exact_player_id_only(self):
        result = compact_battle_analysis(report(), {"redRoles": [{"basicInfo": {"playerId": "101",
            "roleName": "显示名", "userId": "PRIVATE"}}]})
        self.assertEqual(result["players"]["1:英雄1#1"]["name"], "显示名")
        self.assertIsNone(result["players"]["1:英雄2#2"]["name"])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_match_rosters_do_not_reuse_bare_ids_and_archive_time_needs_no_duration_adjustment(self):
        first, second = report(), report()
        second["matchInfo"][0]["heroName"] = "另一英雄"
        first_ref = compact_battle_analysis(first)["teamfights"][0]["participants"][0]["player"]
        second_ref = compact_battle_analysis(second)["teamfights"][0]["participants"][0]["player"]
        self.assertNotEqual(first_ref, second_ref)
        saved = {"status": "ok", "payload": first, "captured_at": "2026-01-02", "game_start_time_epoch": 1767225600}
        with patch("glorybond.storage.battle_analysis.read_saved_analysis", return_value=saved):
            result = worker.read_battle_analysis({"game_seq": "123", "principal": {"scopes": ["game.read"]}})
        self.assertEqual(result["game_started_at"], "2026-01-01T08:00:00+08:00")

    def test_missing_archive_returns_status_without_sdk_enqueue_or_schema_creation(self):
        from glorybond.storage import battle_analysis as store
        from glorybond.integrations import camp
        with patch.object(store, "read_saved_analysis", return_value=None) as read, \
             patch.object(store, "ensure_schema") as schema, patch.object(store, "enqueue_analysis") as enqueue, \
             patch.object(camp, "get_battle_analysis") as sdk:
            result = worker.read_battle_analysis({"game_seq": "123", "principal": {"scopes": ["game.read"]}, "as_of": 100})
            self.assertEqual(result["status"], "not_collected")
            read.assert_called_once_with(123, as_of=100)
            schema.assert_not_called(); enqueue.assert_not_called(); sdk.assert_not_called()
        with patch.object(store, "read_saved_analysis", return_value={"status": "empty", "payload": []}):
            self.assertEqual(worker.read_battle_analysis({"game_seq": "123", "principal": {"scopes": ["game.read"]}})["status"], "empty")


if __name__ == "__main__":
    unittest.main()

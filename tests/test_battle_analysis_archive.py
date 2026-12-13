"""Daily enqueueing is independent; one paced worker request preserves raw data."""

from contextlib import contextmanager
from datetime import date
import unittest
from unittest.mock import MagicMock, Mock, patch

from tools.debugger import import_project_module

COLLECTOR = import_project_module("glorybond.features.game.battle_analysis")
STORE = import_project_module("glorybond.storage.battle_analysis")


def battle(game_seq=99, **extra):
    return dict(GameSeq=game_seq, Params=dict(gameseq=str(game_seq), gameSvrId="server", relaySvrId="relay"), **extra)


def detail():
    return dict(head={"playerId": "detail-player", "roleId": "different-role"},
                battle={"gameType": 4, "mapName": "排位赛"})


def job():
    return dict(game_seq=99, snapshot_date=date(2026, 12, 8), player_id="detail-player",
                game_server_id="server", relay_server_id="relay", request_game_seq="00099", busy_count=0)


class DailyAnalysisTests(unittest.TestCase):
    def setUp(self):
        for obj, name, kwargs in (
            (COLLECTOR.store, "ensure_schema", {}),
            (COLLECTOR.store, "activate_batch", {}),
            (COLLECTOR.store, "enqueue_analysis", {"return_value": True}),
            (COLLECTOR.files, "read_battle_detail", {"return_value": detail()}),
            (COLLECTOR.camp, "get_battle_analysis", {}),
        ):
            patcher = patch.object(obj, name, **kwargs)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def collect(self, *players, on_error=None):
        result = COLLECTOR.enqueue_daily_analyses(list(players), "2026-12-08", on_error=on_error)
        self.get_battle_analysis.assert_not_called()
        return result

    def test_shared_match_queues_once_with_saved_detail_identity_and_no_request(self):
        result = self.collect({"roleid": "role-one", "details": [battle()]},
                              {"roleid": "role-two", "details": [battle()]})
        self.assertEqual(result["queued"], 1)
        self.activate_batch.assert_called_once_with(date(2026, 12, 8))
        self.enqueue_analysis.assert_called_once_with(snapshot_date=date(2026, 12, 8),
            player_id="detail-player", game_seq="99", game_server_id="server", relay_server_id="relay")
        self.enqueue_analysis.return_value = False
        self.assertEqual(self.collect({"details": [battle()]})["existing"], 1)

    def test_enqueue_failure_does_not_prevent_other_matches_or_repeat_shared_match(self):
        error = RuntimeError("storage failed")
        self.enqueue_analysis.side_effect = [error, True]
        report = Mock()
        result = self.collect({"details": [battle(), battle(100)]}, {"details": [battle()]}, on_error=report)
        self.assertEqual((result["queued"], result["failed"]), (1, 1))
        self.assertEqual(self.enqueue_analysis.call_count, 2)
        report.assert_called_once_with(error)

    def test_missing_details_and_non_5v5_skip_without_requests(self):
        self.read_battle_detail.side_effect = [FileNotFoundError(),
            {"battle": {"gameType": 14, "mapName": "2v2巅峰赛"}}]
        result = self.collect({"details": [battle(-1), battle(98, Source="player_client"), battle(), battle(100)]})
        self.assertEqual((result["missing_detail"], result["unsupported"]), (1, 1))
        self.enqueue_analysis.assert_not_called()

    def test_unknown_modes_require_both_complete_five_player_sides(self):
        for red, blue, expected in ((5, 5, True), (4, 5, False), (10, 10, False)):
            value = {"battle": {"gameType": 18, "mapName": "新模式"},
                     "redRoles": [{}] * red, "blueRoles": [{}] * blue}
            self.assertEqual(COLLECTOR._is_five_vs_five(value), expected)
        self.assertTrue(COLLECTOR._is_five_vs_five(detail()))

    def test_missing_identity_and_mismatched_match_do_not_enqueue(self):
        self.read_battle_detail.return_value = {"head": {"roleId": "role", "userId": "user"},
                                                "battle": {"gameType": 4}}
        self.assertEqual(self.collect({"details": [battle()]})["failed"], 1)
        self.read_battle_detail.return_value = detail()
        row = battle(); row["Params"]["gameseq"] = "other"
        self.assertEqual(self.collect({"details": [row]})["failed"], 1)
        self.enqueue_analysis.assert_not_called()

    def test_empty_batch_has_no_io_and_schema_failure_prevents_enqueue(self):
        self.collect({"details": []})
        self.ensure_schema.assert_not_called()
        self.activate_batch.assert_not_called()
        self.ensure_schema.side_effect = RuntimeError("database unavailable")
        with self.assertRaisesRegex(RuntimeError, "database unavailable"):
            self.collect({"details": [battle()]})
        self.enqueue_analysis.assert_not_called()


class AnalysisTickTests(unittest.TestCase):
    def run_tick(self, payload=None, error=None, idle=False, commit_error=False, **overrides):
        finish = Mock()
        report = Mock()

        @contextmanager
        def claim():
            yield None if idle else (dict(job(), **overrides), finish)
            if commit_error:
                raise RuntimeError("commit failed")

        with patch.object(COLLECTOR.store, "ensure_schema"), \
             patch.object(COLLECTOR.store, "next_analysis", side_effect=claim), \
             patch.object(COLLECTOR.camp, "get_battle_analysis", return_value=payload, side_effect=error) as fetch:
            if commit_error:
                with self.assertRaisesRegex(RuntimeError, "commit failed"):
                    COLLECTOR.collect_next_analysis(on_error=report)
                report.assert_not_called()
                return
            result = COLLECTOR.collect_next_analysis(on_error=report)
        return result, fetch, finish, report

    def test_idle_never_calls_camp(self):
        result, fetch, finish, _ = self.run_tick(idle=True)
        self.assertEqual(result, {"status": "idle"})
        fetch.assert_not_called(); finish.assert_not_called()

    def test_one_request_and_raw_empty_or_unknown_fields_preserved(self):
        for payload in ({}, [], {"future": [None, 0, False]}):
            result, fetch, finish, report = self.run_tick(payload=payload)
            self.assertEqual(result["status"], "saved" if payload else "empty")
            fetch.assert_called_once_with(COLLECTOR.camp.session_path(COLLECTOR.data_root),
                game_seq="00099", player_id="detail-player", game_server_id="server", relay_server_id="relay")
            finish.assert_called_once_with(payload=payload)
            report.assert_not_called()

    def test_rate_limit_records_failure_without_requesting_next_match_or_retrying(self):
        error = COLLECTOR.camp.CampError(-30107, "操作频繁")
        result, fetch, finish, report = self.run_tick(error=error)
        self.assertEqual(result["status"], "failed")
        fetch.assert_called_once()
        finish.assert_called_once_with(error=error, busy_count=0, paused_code="-30107")
        self.assertTrue(result["batch_paused"])
        report.assert_called_once_with(error)

    def test_invalid_wire_values_cannot_reach_camp(self):
        for value in (None, 99, "98", "-99", "9.9"):
            result, fetch, finish, report = self.run_tick(request_game_seq=value)
            self.assertEqual(result["status"], "failed")
            fetch.assert_not_called()
            report.assert_called_once()

    def test_http_rate_limit_also_pauses_without_fetching_another_match(self):
        error = RuntimeError("too many requests")
        error.response = Mock(status_code=429)
        result, fetch, finish, report = self.run_tick(error=error)
        self.assertTrue(result["batch_paused"])
        fetch.assert_called_once()
        finish.assert_called_once_with(error=error, busy_count=0, paused_code="429")
        report.assert_called_once_with(error)

    def test_only_consecutive_busy_responses_pause_the_batch(self):
        for n in range(3):
            error = COLLECTOR.camp.CampError(1, "服务繁忙")
            result, fetch, finish, report = self.run_tick(error=error, busy_count=n)
            fetch.assert_called_once()
            self.assertEqual(result["error_code"], "1")
            self.assertEqual(result["batch_paused"], n == 2)
            self.assertEqual(report.call_count, int(n == 2))
            finish.assert_called_once_with(error=error, busy_count=n + 1, paused_code="1" if n == 2 else None)
        result, _, _, _ = self.run_tick(error=TimeoutError(), busy_count=2)
        self.assertEqual(result["busy_count"], 0)
        self.assertFalse(result["batch_paused"])

    def test_database_commit_failure_is_not_reported_as_saved(self):
        self.run_tick(payload={"reportData": {}}, commit_error=True)

    def test_malformed_response_is_terminal_instead_of_blocking_queue_forever(self):
        result, fetch, finish, report = self.run_tick(payload=None)
        self.assertEqual(result["status"], "failed")
        fetch.assert_called_once()
        self.assertIsInstance(finish.call_args.kwargs["error"], ValueError)
        report.assert_called_once()


class AnalysisStorageTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.active = self.connection.__enter__.return_value
        self.cursor = self.active.cursor.return_value.__enter__.return_value
        patcher = patch.object(STORE.database, "_connect", return_value=self.connection)
        patcher.start(); self.addCleanup(patcher.stop)

    def test_busy_or_empty_queue_does_not_reserve_or_yield_request(self):
        for responses in ([{"acquired": False}], [{"acquired": True}, None]):
            self.cursor.fetchone.side_effect = responses
            with STORE.next_analysis() as work:
                self.assertIsNone(work)
        self.active.commit.assert_not_called()

    def test_slot_is_committed_before_request_and_failure_has_no_raw_body(self):
        self.cursor.fetchone.side_effect = [{"acquired": True}, job()]
        with STORE.next_analysis() as work:
            self.active.commit.assert_called_once()
            error = COLLECTOR.camp.CampError(-30107, "private response")
            work[1](error=error)
        statements = self.cursor.execute.call_args_list
        failure = next(c for c in statements if "SET status = 'failed'" in c.args[0])
        self.assertEqual(failure.args[1], ("CampError", "-30107", 99))
        self.assertNotIn("private response", str(statements))
        self.assertFalse(any("INSERT INTO hok.battle_analyses" in c.args[0] for c in statements))

    def test_success_keeps_raw_payload_and_removes_queue_only_in_save_transaction(self):
        for payload, status in (({"future": [None, 0, False]}, "ok"), ({}, "empty")):
            self.cursor.execute.reset_mock()
            self.cursor.fetchone.side_effect = [{"acquired": True}, job()]
            with STORE.next_analysis() as work:
                work[1](payload=payload)
            calls = self.cursor.execute.call_args_list
            insert = next(c for c in calls if "INSERT INTO hok.battle_analyses" in c.args[0])
            self.assertEqual(insert.args[1][-2], status)
            self.assertEqual(insert.args[1][-1].obj, payload)
            self.assertTrue(any("DELETE FROM hok.battle_analysis_queue WHERE" in c.args[0] for c in calls))

    def test_crash_rolls_back_unfinished_save_but_reservation_was_committed(self):
        self.cursor.fetchone.side_effect = [{"acquired": True}, job()]
        error = RuntimeError("worker interrupted")
        with self.assertRaises(RuntimeError):
            with STORE.next_analysis():
                raise error
        self.active.commit.assert_called_once()
        self.assertIs(self.connection.__exit__.call_args.args[1], error)


if __name__ == "__main__":
    unittest.main()

"""Daily report collection is bounded, deduplicated and independent of gameplay exports."""

from contextlib import contextmanager
from datetime import date
import unittest
from unittest.mock import MagicMock, Mock, patch

from tools.debugger import import_project_module

COLLECTOR = import_project_module("glorybond.features.game.battle_analysis")
STORE = import_project_module("glorybond.storage.battle_analysis")


def battle(game_seq=99, **extra):
    return dict(GameSeq=game_seq, Params=dict(gameseq=str(game_seq), gameSvrId="server", relaySvrId="relay"), **extra)


def detail(**extra):
    return dict(head={"playerId": "detail-player", "roleId": "different-role"},
                battle={"gameType": 4, "mapName": "排位赛"}, **extra)


class DailyAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.saved = []
        self.existing = set()

        @contextmanager
        def pending(game_seq):
            if game_seq in self.existing:
                yield None
            else:
                def save(payload, **metadata):
                    self.saved.append((game_seq, payload, metadata))
                    self.existing.add(game_seq)
                    return True
                yield save

        for obj, name, kwargs in (
            (COLLECTOR.store, "ensure_schema", {}),
            (COLLECTOR.store, "pending_analysis", {"side_effect": pending}),
            (COLLECTOR.files, "read_battle_detail", {"return_value": detail()}),
            (COLLECTOR.camp, "get_battle_analysis", {"return_value": {"newGameReport": 0, "unknown": [None, 0]}}),
        ):
            patcher = patch.object(obj, name, **kwargs)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def collect(self, *players, on_error=None):
        return COLLECTOR.collect_daily_analyses(list(players), "2026-12-08", on_error=on_error)

    def test_shared_match_uses_detail_player_identity_once_and_preserves_raw_response(self):
        result = self.collect({"roleid": "role-one", "details": [battle()]},
                              {"roleid": "role-two", "details": [battle()]})
        self.assertEqual(result["saved"], 1)
        self.get_battle_analysis.assert_called_once_with(
            COLLECTOR.camp.session_path(COLLECTOR.data_root), player_id="detail-player", game_seq="99",
            game_server_id="server", relay_server_id="relay")
        self.assertEqual(self.saved[0][1], {"newGameReport": 0, "unknown": [None, 0]})
        self.assertEqual(self.saved[0][2]["snapshot_date"], date(2026, 12, 8))
        self.collect({"details": [battle()]})
        self.get_battle_analysis.assert_called_once()

    def test_failed_match_is_not_retried_for_another_player_and_other_matches_continue(self):
        error = TimeoutError("request failed")
        self.get_battle_analysis.side_effect = [error, {"reportData": {}}]
        report = Mock()
        result = self.collect({"details": [battle(), battle(100)]}, {"details": [battle()]}, on_error=report)
        self.assertEqual((result["saved"], result["failed"]), (1, 1))
        self.assertEqual(self.get_battle_analysis.call_count, 2)
        self.assertEqual([row[0] for row in self.saved], [100])
        report.assert_called_once_with(error)

    def test_empty_success_is_saved_and_never_presented_as_a_complete_report(self):
        for raw in ({}, []):
            self.get_battle_analysis.return_value = raw
            seq = 100 + len(self.saved)
            result = self.collect({"details": [battle(seq)]})
            self.assertEqual((result["saved"], result["empty"]), (1, 1))
            self.assertEqual(self.saved[-1][1], raw)

    def test_missing_details_and_non_5v5_skip_without_remote_or_detail_fetch(self):
        self.read_battle_detail.side_effect = [FileNotFoundError(),
            {"battle": {"gameType": 14, "mapName": "2v2巅峰赛"}}]
        result = self.collect({"details": [battle(-1), battle(98, Source="player_client"), battle(), battle(100)]})
        self.assertEqual((result["missing_detail"], result["unsupported"]), (1, 1))
        self.get_battle_analysis.assert_not_called()

    def test_unknown_modes_require_both_complete_five_player_sides(self):
        for red, blue, expected in ((5, 5, True), (4, 5, False), (10, 10, False)):
            value = {"battle": {"gameType": 18, "mapName": "新模式"},
                     "redRoles": [{}] * red, "blueRoles": [{}] * blue}
            self.assertEqual(COLLECTOR._is_five_vs_five(value), expected)
        self.assertTrue(COLLECTOR._is_five_vs_five(detail()))

    def test_missing_player_id_or_mismatched_match_never_uses_role_or_user_identity(self):
        report = Mock()
        self.read_battle_detail.return_value = {"head": {"roleId": "role", "userId": "user"},
                                                "battle": {"gameType": 4}}
        self.assertEqual(self.collect({"details": [battle()]}, on_error=report)["failed"], 1)
        self.read_battle_detail.return_value = detail()
        row = battle(); row["Params"]["gameseq"] = "other"
        self.assertEqual(self.collect({"details": [row]}, on_error=report)["failed"], 1)
        self.get_battle_analysis.assert_not_called()

    def test_schema_failure_stops_before_network_and_empty_batch_has_no_io(self):
        self.collect({"details": []})
        self.ensure_schema.assert_not_called()
        self.ensure_schema.side_effect = RuntimeError("database unavailable")
        with self.assertRaisesRegex(RuntimeError, "database unavailable"):
            self.collect({"details": [battle()]})
        self.get_battle_analysis.assert_not_called()

    def test_commit_failure_is_not_counted_as_saved(self):
        @contextmanager
        def failed_commit(game_seq):
            yield Mock(return_value=True)
            raise RuntimeError("commit failed")

        self.pending_analysis.side_effect = failed_commit
        report = Mock()
        result = self.collect({"details": [battle()]}, on_error=report)
        self.assertEqual((result["saved"], result["failed"]), (0, 1))
        report.assert_called_once()


class AnalysisStorageTests(unittest.TestCase):
    def setUp(self):
        connection = MagicMock()
        self.connection = connection
        self.cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        patcher = patch.object(STORE.database, "_connect", return_value=connection)
        patcher.start(); self.addCleanup(patcher.stop)

    def test_existing_or_locked_matches_never_yield_a_writer(self):
        for responses in ([{"acquired": False}], [{"acquired": True}, {"exists": 1}]):
            self.cursor.fetchone.side_effect = responses
            with STORE.pending_analysis(99) as save:
                self.assertIsNone(save)
        self.assertFalse(any("INSERT" in call.args[0] for call in self.cursor.execute.call_args_list))

    def test_parameterized_insert_keeps_raw_nulls_and_marks_empty_success(self):
        for payload, status in (({"future": [None, 0, False]}, "ok"), ({}, "empty"), ([], "empty")):
            self.cursor.fetchone.side_effect = [{"acquired": True}, None]
            self.cursor.rowcount = 1
            with STORE.pending_analysis(99) as save:
                self.assertTrue(save(payload, snapshot_date=date(2026, 12, 8), player_id="detail-player",
                                     game_server_id="server", relay_server_id="relay"))
            statement, params = self.cursor.execute.call_args.args
            self.assertIn("ON CONFLICT (game_seq) DO NOTHING", statement)
            self.assertEqual(params[-2], status)
            self.assertEqual(params[-1].obj, payload)

    def test_network_exception_reaches_connection_context_for_rollback(self):
        self.cursor.fetchone.side_effect = [{"acquired": True}, None]
        error = TimeoutError("request failed")
        with self.assertRaises(TimeoutError):
            with STORE.pending_analysis(99):
                raise error
        self.assertIs(self.connection.__exit__.call_args.args[1], error)
        self.assertFalse(any("INSERT" in call.args[0] for call in self.cursor.execute.call_args_list))


if __name__ == "__main__":
    unittest.main()

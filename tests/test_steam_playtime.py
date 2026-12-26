"""Offline lifetime-counter, persistence boundary and collection regression tests."""

from datetime import date, datetime, timedelta, timezone
import json
import unittest
from unittest.mock import Mock, patch

from tools.debugger import import_project_module

STEAM = import_project_module("glorybond.features.game.steam_playtime")
API = import_project_module("glorybond.integrations.steam")
STORE = import_project_module("glorybond.storage.steam_playtime")


def snapshot(day, minutes=100, *, games=None, status="ok", hour=3, minute=25):
    day = date.fromisoformat(day)
    return {"snapshot_date": day, "observed_at": datetime(day.year, day.month, day.day, hour, minute,
            tzinfo=STEAM.ZONE), "status": status,
            "games": games if games is not None else {"10": {"name": "Game", "minutes": minutes}}}


class SteamPlaytimeTests(unittest.TestCase):
    def setUp(self):
        for field, value in (("bound_hour", 3), ("bound_minute", 30)):
            patcher = patch.object(STEAM, field, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def summary(self, rows, start="2026-12-01", end="2026-12-02", **kwargs):
        return STEAM.summarize_snapshots(rows, date.fromisoformat(start), date.fromisoformat(end), **kwargs)

    def test_inclusive_dates_use_next_archive_batch_and_minutes_not_lifetime(self):
        rows = [snapshot("2026-12-01", 10000), snapshot("2026-12-02", 10060), snapshot("2026-12-03", 10150)]
        rows[0]["observed_at"] = rows[0]["observed_at"].astimezone(timezone.utc)
        result = self.summary(rows, appid=10)
        self.assertEqual(result["games"][0]["known_minutes"], 150)
        self.assertEqual(result["games"][0]["known_hours"], 2.5)
        self.assertEqual([day["minutes"] for day in result["days"]], [60, 90])
        self.assertTrue(result["complete"])
        self.assertTrue(result["estimated"])
        self.assertEqual(result["days"][0]["observed_from"], "2026-12-01T03:25:00+08:00")
        self.assertEqual(result["day_boundary_time"], "03:25")

    def test_first_snapshot_never_counts_prior_lifetime_or_missing_days_as_zero(self):
        result = self.summary([snapshot("2026-12-02", 10000), snapshot("2026-12-03", 10000)], appid=10)
        self.assertEqual([day["minutes"] for day in result["days"]], [None, 0])
        self.assertEqual(result["games"][0]["known_minutes"], 0)
        self.assertEqual(result["games"][0]["unknown_days"], 1)
        self.assertFalse(result["complete"])
        self.assertIsNone(self.summary([], appid=10)["games"][0]["known_minutes"])

    def test_gap_failed_and_late_samples_are_not_interpolated(self):
        for middle, reason in [(None, "missing_snapshot"),
                               (snapshot("2026-12-02", status="unavailable"), "unavailable_snapshot"),
                               (snapshot("2026-12-02", hour=12), "outside_sampling_window"),
                               (snapshot("2026-12-02", hour=0, minute=5), "outside_sampling_window")]:
            with self.subTest(reason=reason):
                rows = [snapshot("2026-12-01"), snapshot("2026-12-03", 500)]
                if middle:
                    rows.insert(1, middle)
                result = self.summary(rows, appid=10)
                self.assertEqual([day["status"] for day in result["days"]], [reason, reason])
                self.assertIsNone(result["games"][0]["known_minutes"])

    def test_sampling_window_follows_boundary_config_and_one_hour_archive_grace(self):
        with patch.object(STEAM, "bound_hour", 4), patch.object(STEAM, "bound_minute", 15):
            rows = [snapshot("2026-12-01", 100, hour=4, minute=10),
                    snapshot("2026-12-02", 160, hour=5, minute=10)]
            result = self.summary(rows, end="2026-12-01", appid=10)
            self.assertEqual(result["day_boundary_time"], "04:10")
            self.assertEqual(result["games"][0]["known_minutes"], 60)
            rows[1]["observed_at"] += timedelta(seconds=1)
            self.assertFalse(self.summary(rows, end="2026-12-01", appid=10)["complete"])

    def test_query_before_first_batch_is_empty_but_database_failures_still_surface(self):
        from psycopg.errors import UndefinedTable, OperationalError
        from unittest.mock import MagicMock
        connection = MagicMock()
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        with patch.object(STORE.database, "_connect", return_value=connection):
            cursor.execute.side_effect = UndefinedTable("not created yet")
            self.assertEqual(STORE.read_snapshots("account", date(2026, 12, 1), date(2026, 12, 2)), [])
            cursor.execute.side_effect = OperationalError("offline")
            with self.assertRaises(OperationalError):
                STORE.read_snapshots("account", date(2026, 12, 1), date(2026, 12, 2))

    def test_new_or_disappeared_games_and_counter_decrease_keep_unknown(self):
        rows = [snapshot("2026-12-01", games={"20": {"name": "Old", "minutes": 500}}),
                snapshot("2026-12-02", 200), snapshot("2026-12-03", 190), snapshot("2026-12-04", 210)]
        result = self.summary(rows, end="2026-12-03", appid=10)
        self.assertEqual([day["status"] for day in result["days"]],
                         ["missing_game_baseline", "counter_decreased", "ok"])
        self.assertEqual(result["games"][0]["known_minutes"], 20)
        self.assertEqual(result["games"][0]["unknown_days"], 2)
        disappeared = self.summary(rows, appid=20)
        self.assertIsNone(disappeared["games"][0]["known_minutes"])

    def test_historical_wallpaper_snapshots_are_excluded_from_daily_results(self):
        rows = [snapshot("2026-12-01", games={
            "10": {"name": "Game", "minutes": 100},
            "431960": {"name": "Wallpaper Engine", "minutes": 5000}}),
            snapshot("2026-12-02", games={
                "10": {"name": "Game", "minutes": 160},
                "431960": {"name": "Wallpaper Engine", "minutes": 5600}})]
        result = self.summary(rows, end="2026-12-01")
        self.assertEqual(result["total_games"], 1)
        self.assertEqual(result["games"][0]["known_minutes"], 60)
        self.assertEqual(result["games"][0]["appid"], 10)
        with self.assertRaisesRegex(ValueError, "不计入游戏时长"):
            self.summary(rows, end="2026-12-01", appid=431960)

    def test_query_validates_before_storage_and_uses_current_account_binding(self):
        with patch.object(STEAM, "steam_userlist", {"player": "new-account"}), \
             patch.object(STEAM, "_now", return_value=datetime(2026, 12, 7, tzinfo=STEAM.ZONE)), \
             patch.object(STORE, "read_snapshots", return_value=[]) as read:
            for start, end in [("2026-12-02", "2026-12-01"), ("2026-02-30", "2026-12-01"),
                               ("2026-12-01", "2026-12-07"), ("2020-01-01", "2026-12-01")]:
                with self.assertRaises(ValueError):
                    STEAM.steam_playtime_process("player", start, end)
            with self.assertRaises(ValueError):
                STEAM.steam_playtime_process("unknown", "2026-12-01", "2026-12-02")
            read.assert_not_called()
            result = STEAM.steam_playtime_process("player", "2026-12-01", "2026-12-02")
            read.assert_called_once_with("new-account", date(2026, 12, 1), date(2026, 12, 3))
            self.assertFalse(result["complete"])
            self.assertNotIn("new-account", json.dumps(result))
            with self.assertRaisesRegex(ValueError, "不计入游戏时长"):
                STEAM.steam_playtime_process("player", "2026-12-01", "2026-12-02", appid=431960)
            read.assert_called_once()

    def test_game_and_daily_pages_are_explicit_and_fit_business_tool_budget(self):
        start = date(2025, 1, 1)
        rows = [snapshot((start + timedelta(days=day)).isoformat(), games={
            str(game): {"name": "名" * 100, "minutes": day * game} for game in range(1, 61)})
            for day in range(367)]
        result = self.summary(rows, start.isoformat(), (start + timedelta(days=365)).isoformat())
        self.assertEqual(result["total_games"], 60)
        self.assertEqual(result["next_offset"], 20)
        self.assertEqual(result["games"][0]["appid"], 60)
        self.assertLess(len(json.dumps(result, ensure_ascii=False)), 12000)
        detailed = self.summary(rows, start.isoformat(), (start + timedelta(days=365)).isoformat(), appid=60)
        self.assertEqual(len(detailed["days"]), 31)
        self.assertEqual(detailed["next_daily_start_date"], "2025-02-01")
        self.assertEqual(detailed["games"][0]["known_days"], 366)
        self.assertLess(len(json.dumps(detailed, ensure_ascii=False)), 12000)

    def test_collector_deduplicates_accounts_restarts_and_records_failures_without_secrets(self):
        saved = {}

        def save(account, day, observed, games, status="ok"):
            if (account, day) in saved:
                return False
            saved[account, day] = {"status": status, "games": games}
            return True

        with patch.object(STEAM, "steam_userlist", {"a": "one", "alias": "one", "b": "two"}), \
             patch.object(STEAM, "confs", {"Steam": {"api_key": "secret"}}), \
             patch.object(STEAM, "_now", return_value=datetime(2026, 12, 1, 3, 25, tzinfo=STEAM.ZONE)), \
             patch.object(STORE, "ensure_schema"), \
             patch.object(STORE, "read_snapshots", side_effect=lambda account, start, end: [saved[account, start]]
                          if (account, start) in saved else []), \
             patch.object(STORE, "save_snapshot", side_effect=save), \
             patch.object(STEAM.api, "steam_api_owned_games", side_effect=[
                 RuntimeError("https://api.test/?key=secret"), {
                     "10": {"name": "Game", "minutes": 1000},
                     "431960": {"name": "Wallpaper Engine", "minutes": 9000}}]) as read:
            errors = []
            self.assertEqual(STEAM.collect_daily_snapshots(on_error=errors.append), {"saved": 1, "failed": 1, "skipped": 0})
            self.assertEqual(STEAM.collect_daily_snapshots(), {"saved": 0, "failed": 0, "skipped": 2})
            self.assertEqual(read.call_count, 2)
            self.assertNotIn("secret", str(errors) + str(saved))
            self.assertEqual(saved["one", date(2026, 12, 1)]["status"], "unavailable")
            self.assertEqual(saved["two", date(2026, 12, 1)]["games"],
                             {"10": {"name": "Game", "minutes": 1000}})


class SteamAdapterTests(unittest.TestCase):
    def test_private_or_malformed_libraries_are_not_empty_success_or_zero_counters(self):
        for payload in ({}, {"game_count": 1}, {"game_count": 1, "games": []},
                        {"game_count": 1, "games": [{"appid": 10}]},
                        {"game_count": 1, "games": [{"appid": 10, "playtime_forever": -1}]}):
            with self.subTest(payload=payload), patch.object(API, "clash_request",
                    return_value=Mock(json=lambda: {"response": payload})):
                with self.assertRaises(RuntimeError):
                    API.steam_api_owned_games("secret", "one")
        with patch.object(API, "clash_request", side_effect=RuntimeError("URL key=secret")):
            with self.assertRaises(RuntimeError) as error:
                API.steam_api_owned_games("secret", "one")
            self.assertNotIn("secret", str(error.exception))

    def test_valid_empty_and_full_libraries_and_request_contract(self):
        for payload, expected in [({"game_count": 0}, {}),
                ({"game_count": 1, "games": [{"appid": 10, "name": "Game", "playtime_forever": 150}]},
                 {"10": {"name": "Game", "minutes": 150}}),
                ({"game_count": 2, "games": [
                    {"appid": 431960, "name": "Wallpaper Engine"},
                    {"appid": 10, "name": "Game", "playtime_forever": 150}]},
                 {"10": {"name": "Game", "minutes": 150}})]:
            response = Mock(json=lambda: {"response": payload})
            with patch.object(API, "clash_request", return_value=response) as request:
                self.assertEqual(API.steam_api_owned_games("secret", "one"), expected)
                response.raise_for_status.assert_called_once()
                self.assertEqual(request.call_args.kwargs["params"]["include_played_free_games"], 1)
                self.assertEqual(request.call_args.kwargs["params"]["include_appinfo"], 1)
                self.assertEqual(request.call_args.kwargs["params"]["steamid"], "one")

    def test_recent_games_excludes_wallpaper_engine_by_appid(self):
        response = Mock(json=lambda: {"response": {"games": [
            {"appid": 431960, "name": "Localized name", "playtime_2weeks": 600},
            {"appid": 10, "name": "Game", "playtime_2weeks": 60}]}})
        with patch.object(API, "clash_request", return_value=response):
            self.assertEqual(API.steam_api_recent_games("secret", "one"),
                             [{"appid": 10, "name": "Game", "playtime_2weeks": 60}])


if __name__ == "__main__":
    unittest.main()

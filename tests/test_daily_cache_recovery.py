"""Daily caches recover from empty news and mixed-key ranking archives offline."""
import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from tools.debugger import import_project_module

FILES = import_project_module("glorybond.storage.files")
API = import_project_module("glorybond.integrations.api")
CLOCK = import_project_module("glorybond.time")
DATABASE = import_project_module("glorybond.storage.database")


def scheduler_function(name, state):
    source = ast.parse(Path("src/glorybond/apps/qq/scheduler.py").read_text())
    node = next(node for node in source.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name)
    node.decorator_list = []
    scope = {"dmc": state, "log_message": Mock(), "fetch_news_pmpt": "synthetic news request",
             "hero_ranklist_rankids": {"first": 0, "second": 7},
             "_news_cache_lock": threading.Lock(), "_hero_rank_cache_lock": threading.Lock()}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "daily_cache", "exec"), scope)
    return scope[name]


class DailyNewsRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.path = Path(root) / "news.txt"
        self.state = SimpleNamespace(today_news="previous day")
        self.load = scheduler_function("_fetch_news_impl", self.state)
        self.stack.enter_context(patch.object(CLOCK, "date_r", return_value="2099-01-01"))
        self.stack.enter_context(patch.object(FILES, "news_text_path", return_value=str(self.path)))

    def test_empty_existing_file_does_not_block_later_success(self):
        self.path.write_text("")
        with patch.object(API, "ark_api", side_effect=["", "recovered news"]) as request:
            with self.assertRaisesRegex(RuntimeError, "未返回正文"):
                self.load()
            self.assertEqual(self.path.read_text(), "")
            self.assertEqual(self.state.today_news, "")
            self.load()
            self.load()
        self.assertEqual(request.call_count, 2)
        self.assertEqual(self.path.read_text(), "recovered news")
        self.assertEqual(self.state.today_news, "recovered news")

    def test_missing_cache_is_not_created_for_empty_response(self):
        for response in (None, "", " \n\t"):
            with self.subTest(response=response), patch.object(API, "ark_api", return_value=response):
                with self.assertRaises(RuntimeError):
                    self.load()
                self.assertFalse(self.path.exists())

    def test_valid_cache_is_preserved_without_request(self):
        self.path.write_text("saved news\n")
        with patch.object(API, "ark_api") as request:
            self.load()
        request.assert_not_called()
        self.assertEqual(self.state.today_news, "saved news\n")

    def test_overlapping_startup_and_schedule_make_one_request(self):
        entered, release = threading.Event(), threading.Event()
        def fetch(_prompt):
            entered.set()
            self.assertTrue(release.wait(timeout=5))
            return "shared result"
        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(API, "ark_api", side_effect=fetch) as request:
            first = pool.submit(self.load)
            self.assertTrue(entered.wait(timeout=5))
            second = pool.submit(self.load)
            release.set()
            first.result(timeout=5)
            second.result(timeout=5)
        self.assertEqual(request.call_count, 1)


class HeroRankCacheRecoveryTests(unittest.TestCase):
    def test_new_day_replaces_old_string_keys_with_complete_fresh_payload(self):
        state = SimpleNamespace(herorank={"0": {"title": "old"}, "7": {"title": "old"}, "99": {"title": "retired"}})
        load = scheduler_function("_fetch_herorank_impl", state)
        fresh = [{"title": "new zero", "list": []}, {"title": "new seven", "list": []}]
        with patch.object(CLOCK, "date_r", return_value="2099-01-02"), \
             patch.object(FILES, "hero_rank_archive_path", return_value="unused.json"), \
             patch.object(FILES, "read_hero_rank", return_value=None), \
             patch.object(API, "wzry_get_official", side_effect=fresh), patch.object(FILES, "writerl") as save:
            load()
        self.assertEqual(state.herorank, {"0": fresh[0], "7": fresh[1]})
        save.assert_called_once_with("unused.json", state.herorank)

    def test_partial_fetch_failure_never_publishes_mixed_days(self):
        old = {"0": {"title": "old"}}
        state = SimpleNamespace(herorank=old)
        load = scheduler_function("_fetch_herorank_impl", state)
        with patch.object(CLOCK, "date_r", return_value="2099-01-02"), \
             patch.object(FILES, "hero_rank_archive_path", return_value="unused.json"), \
             patch.object(FILES, "read_hero_rank", return_value=None), \
             patch.object(API, "wzry_get_official", side_effect=[{"list": []}, None]), \
             patch.object(FILES, "writerl") as save:
            with self.assertRaisesRegex(RuntimeError, "有效榜单"):
                load()
        save.assert_not_called()
        self.assertIs(state.herorank, old)

    def test_emergency_cache_is_resynced_without_request(self):
        for emergency_file in (True, False):
            with self.subTest(emergency_file=emergency_file):
                stored = {"0": {"list": []}, "7": {"list": []}}
                state = SimpleNamespace(herorank={})
                load = scheduler_function("_fetch_herorank_impl", state)
                with patch.object(CLOCK, "date_r", return_value="2099-01-02"), \
                     patch.object(FILES, "hero_rank_archive_path", return_value="unused.json"), \
                     patch.object(FILES, "file_exist", return_value=emergency_file), \
                     patch.object(FILES, "read_hero_rank", return_value=stored), \
                     patch.object(API, "wzry_get_official") as request, \
                     patch.object(FILES, "retry_hero_rank_archive") as retry, patch.object(FILES, "writerl") as save:
                    load()
                request.assert_not_called()
                save.assert_not_called()
                self.assertEqual(retry.call_count, int(emergency_file))
                self.assertEqual(state.herorank, stored)

    def test_failed_database_retry_preserves_original_emergency_file(self):
        with tempfile.TemporaryDirectory() as root, patch.object(FILES, "data_root", root), \
             patch.object(DATABASE, "replace_hero_rank_date", side_effect=RuntimeError("database unavailable")):
            path = Path(FILES.hero_rank_archive_path("2099-01-02"))
            path.parent.mkdir()
            original = b'{"0":{"title":"old"},"0":{"title":"new"}}'
            path.write_bytes(original)
            result = FILES.retry_hero_rank_archive("2099-01-02", {"0": {"title": "new"}})
            self.assertFalse(result)
            self.assertEqual(path.read_bytes(), original)

    def test_storage_collapses_mixed_keys_before_inserting_snapshots_and_entries(self):
        old = {"title": "old", "list": [{"heroId": 1}]}
        new = {"title": "new", "list": [{"heroId": 2}, {"heroId": 3}]}
        connection = Mock()
        cursor = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        cursor.__enter__ = Mock(return_value=cursor)
        cursor.__exit__ = Mock(return_value=False)
        connection.cursor.return_value = cursor
        seen = {}
        entries = []
        def execute(sql, values):
            if "INSERT INTO hok.hero_rank_snapshots" in sql:
                key = values[:2]
                if key in seen:
                    raise AssertionError("duplicate snapshot primary key")
                seen[key] = values[2]
            elif "INSERT INTO hok.hero_rank_entries" in sql:
                entries.append(values[3])
        cursor.execute.side_effect = execute
        with patch.object(DATABASE, "_connect", return_value=connection):
            result = DATABASE.replace_hero_rank_date("2099-01-02", {"0": old, 0: new})
        self.assertEqual(seen, {("2099-01-02", 0): "new"})
        self.assertEqual(entries, [2, 3])
        self.assertEqual(result, {"hero_rank_snapshots": 1, "hero_rank_entries": 2})


class DailyCacheSchedulingTests(unittest.IsolatedAsyncioTestCase):
    async def test_network_loaders_run_outside_event_loop(self):
        source = ast.parse(Path("src/glorybond/apps/qq/scheduler.py").read_text())
        for name in ("fetch_news", "fetch_herorank"):
            with self.subTest(name=name):
                node = next(node for node in source.body if isinstance(node, ast.AsyncFunctionDef) and node.name == name)
                options = {kw.arg: ast.literal_eval(kw.value) for kw in node.decorator_list[0].keywords}
                self.assertEqual(options["max_instances"], 1)
                self.assertTrue(options["coalesce"])
                node.decorator_list = []
                operation = Mock()
                scope = {"asyncio": asyncio, "_" + name + "_impl": operation}
                exec(compile(ast.Module(body=[node], type_ignores=[]), "daily_cache", "exec"), scope)
                with patch.object(asyncio, "to_thread", new_callable=AsyncMock) as background:
                    await scope[name]()
                background.assert_awaited_once_with(operation)


if __name__ == "__main__":
    unittest.main()

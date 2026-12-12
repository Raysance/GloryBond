"""Only exhausted failures should generate public archive diagnostics."""
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from tools.debugger import import_project_module


class SteamScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_archive_batch_calls_collection_with_partial_error_reporting(self):
        facade = import_project_module("glorybond.features.facade")
        source = ast.parse(Path("src/glorybond/apps/qq/scheduler.py").read_text())
        node = next(n for n in source.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "steam_daily_snapshots")
        self.assertEqual(node.decorator_list, [])
        scope = {"asyncio": asyncio, "report_exception": Mock(), "log_message": Mock()}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "steam_schedule", "exec"), scope)
        error = RuntimeError("Steam unavailable")

        def collect(*, on_error):
            on_error(error)
            return {"saved": 1, "failed": 1, "skipped": 0}

        with patch.object(facade, "collect_steam_daily_snapshots", side_effect=collect):
            await scope["steam_daily_snapshots"]()
        scope["report_exception"].assert_called_once_with(error, operation="Steam 每日时长采集", partial=True)
        self.assertIn("'saved': 1", scope["log_message"].call_args.args[0])

    async def test_archive_and_steam_both_finish_when_either_fails(self):
        for failing in ("archive", "steam", None):
            with self.subTest(failing=failing):
                source = ast.parse(Path("src/glorybond/apps/qq/scheduler.py").read_text())
                node = next(n for n in source.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "dump_today")
                cron = node.decorator_list[0]
                options = {kw.arg: eval(compile(ast.Expression(kw.value), "cron", "eval"),
                                       {"bound_hour": 3, "bound_minute": 30}) for kw in cron.keywords}
                self.assertEqual((options["hour"], options["minute"]), (3, 25))
                self.assertEqual(options["max_instances"], 1)
                self.assertTrue(options["coalesce"])
                node.decorator_list = []
                finished = []

                async def collect():
                    await asyncio.sleep(0)
                    finished.append("steam")
                    if failing == "steam":
                        raise RuntimeError("steam failed")

                def archive():
                    finished.append("archive")
                    if failing == "archive":
                        raise RuntimeError("archive failed")

                scope = {"asyncio": asyncio, "_dump_today_impl": archive,
                         "steam_daily_snapshots": AsyncMock(side_effect=collect)}
                exec(compile(ast.Module(body=[node], type_ignores=[]), "batch", "exec"), scope)
                if failing:
                    with self.assertRaisesRegex(RuntimeError, failing + " failed"):
                        await scope["dump_today"]()
                else:
                    await scope["dump_today"]()
                self.assertEqual(set(finished), {"archive", "steam"})


class AnalysisScheduleTests(unittest.TestCase):
    def test_battle_analysis_has_no_schedule_or_startup_entry(self):
        source = ast.parse(Path("src/glorybond/apps/qq/scheduler.py").read_text())
        functions = {n.name for n in source.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.assertNotIn("battle_analysis_archive", functions)
        imports = {alias.name for node in ast.walk(source) if isinstance(node, (ast.Import, ast.ImportFrom))
                   for alias in node.names}
        self.assertTrue(imports.isdisjoint({"enqueue_battle_analyses", "collect_next_battle_analysis",
                                           "enqueue_daily_analyses", "collect_next_analysis"}))
        jobs = {ast.literal_eval(kw.value) for node in ast.walk(source) if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute) and node.func.attr == "scheduled_job"
                for kw in node.keywords if kw.arg == "id"}
        self.assertNotIn("battle_analysis_archive", jobs)
        self.assertIn("dump_today", jobs)


class ArchiveErrorsTests(unittest.TestCase):
    def run_archive(self, users, outcomes):
        facade = import_project_module("glorybond.features.facade")
        files = import_project_module("glorybond.storage.files")
        source = ast.parse(Path("src/glorybond/apps/qq/scheduler.py").read_text())
        node = next(n for n in source.body if isinstance(n, ast.FunctionDef) and n.name == "_dump_today_impl")
        scope = {"userlist": users, "dmc": SimpleNamespace(),
                 "time": SimpleNamespace(sleep=Mock()), "log_message": Mock(), "report_exception": Mock()}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "archive", "exec"), scope)
        with patch.object(facade, "wzry_data", side_effect=outcomes) as fetch, \
             patch.object(files, "daily_history_path", return_value="archive.json"), \
             patch.object(files, "personal_history_path", return_value="personal.json"), \
             patch.object(files, "writerl") as write, \
             patch.object(facade, "enqueue_battle_analyses", side_effect=AssertionError("archiving disabled")) as enqueue, \
             patch.object(facade, "collect_next_battle_analysis", side_effect=AssertionError("archiving disabled")) as collect:
            scope["_dump_today_impl"]()
            enqueue.assert_not_called()
            collect.assert_not_called()
        return scope, fetch, write

    def test_recovered_failure_is_not_reported_or_duplicated_in_archive(self):
        scope, fetch, write = self.run_archive({"one": 1, "two": 2}, [TimeoutError(), {"key": "two"}, {"key": "one"}])
        scope["report_exception"].assert_not_called()
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(write.call_args.args[1], [{"key": "two"}, {"key": "one"}])
        dates = {call.kwargs["target_date"] for call in fetch.call_args_list}
        self.assertEqual(len(dates), 1)

    def test_exhausted_failure_reports_once_and_preserves_success(self):
        error = TimeoutError()
        scope, fetch, write = self.run_archive({"one": 1, "two": 2}, [error, {"key": "two"}, error, error])
        self.assertEqual(fetch.call_count, 4)
        scope["report_exception"].assert_called_once_with(error, operation="每日战绩归档", partial=True)
        self.assertEqual(write.call_args.args[1], [{"key": "two"}])

    def test_daily_export_saves_without_battle_analysis_requests_or_diagnostics(self):
        scope, fetch, write = self.run_archive({"one": 1}, [{"key": "one"}])
        fetch.assert_called_once()
        self.assertEqual(write.call_args.args[1], [{"key": "one"}])
        scope["report_exception"].assert_not_called()

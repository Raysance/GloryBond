"""Opt-in real PostgreSQL checks, confined to a disposable synthetic schema."""

from contextlib import contextmanager
from datetime import date
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from tools.debugger import import_project_module

STORE = import_project_module("glorybond.storage.battle_analysis")
SCHEMA_SQL = Path("src/glorybond/storage/sql/battle_analysis.sql").read_text()


@unittest.skipUnless(os.environ.get("HOK_TEST_POSTGRES_DSN"), "requires an explicit PostgreSQL test connection")
class AnalysisPostgresTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg.rows import dict_row
        self.schema = "analysis_test_" + uuid4().hex
        self.connect = lambda: psycopg.connect(os.environ["HOK_TEST_POSTGRES_DSN"], row_factory=dict_row,
            options="-c statement_timeout=10000 -c lock_timeout=2000")
        self.admin = self.connect()
        self.addCleanup(self.admin.close)
        self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.admin.execute(SCHEMA_SQL.replace("hok.", self.schema + "."))
        self.admin.commit()
        self.addCleanup(self.drop_schema)
        schema = self.schema
        connect = self.connect

        class Cursor:
            def __init__(self, cursor):
                self.raw = cursor
            def execute(self, sql, params=None):
                sql = sql.replace("hok.", schema + ".").replace("glorybond.battle_analysis_queue", schema)
                return self.raw.execute(sql, params)
            def __getattr__(self, name):
                return getattr(self.raw, name)

        class Connection:
            def __init__(self, connection):
                self.raw = connection
            @contextmanager
            def cursor(self):
                with self.raw.cursor() as cursor:
                    yield Cursor(cursor)
            def commit(self):
                self.raw.commit()

        @contextmanager
        def isolated_connection():
            with connect() as connection:
                yield Connection(connection)

        patcher = patch.object(STORE.database, "_connect", side_effect=isolated_connection)
        patcher.start(); self.addCleanup(patcher.stop)

    def drop_schema(self):
        self.admin.rollback()
        self.admin.execute(f'DROP SCHEMA "{self.schema}" CASCADE')
        self.admin.commit()

    def enqueue(self, seq):
        return STORE.enqueue_analysis(game_seq=seq, snapshot_date=date(2026, 12, 8),
            player_id="synthetic", game_server_id="server", relay_server_id="relay")

    def sql(self, query, params=None):
        result = self.admin.execute(query.replace("hok.", self.schema + "."), params)
        rows = result.fetchall() if result.description else []
        self.admin.commit()
        return rows

    def release_slot(self):
        self.sql("UPDATE hok.battle_analysis_pacing SET next_attempt_at=clock_timestamp()-interval '1 second'")

    def test_pacing_concurrency_failure_and_existing_reports(self):
        self.assertTrue(self.enqueue(1)); self.assertFalse(self.enqueue(1))
        self.assertTrue(self.enqueue(2))
        with STORE.next_analysis() as work:
            self.assertEqual(work[0]["game_seq"], 1)
            with STORE.next_analysis() as concurrent:
                self.assertIsNone(concurrent)
            # Independently committed before any external request.
            remaining = self.sql("SELECT extract(epoch FROM next_attempt_at-clock_timestamp()) AS seconds FROM hok.battle_analysis_pacing")[0]["seconds"]
            self.assertGreater(remaining, 0); self.assertLessEqual(remaining, 300)
            work[1](payload={"future": [None, 0, False]})
        self.assertEqual(self.sql("SELECT payload FROM hok.battle_analyses WHERE game_seq=1")[0]["payload"], {"future": [None, 0, False]})
        self.assertFalse(self.enqueue(1))
        with STORE.next_analysis() as restarted:
            self.assertIsNone(restarted)
        self.release_slot()
        with STORE.next_analysis() as work:
            self.assertEqual(work[0]["game_seq"], 2)
            work[1](error=TimeoutError("private response"))
        self.assertEqual(self.sql("SELECT status,error_type,error_code FROM hok.battle_analysis_queue"),
                         [{"status": "failed", "error_type": "TimeoutError", "error_code": ""}])
        self.release_slot()
        with STORE.next_analysis() as work:
            self.assertIsNone(work)
        self.assertFalse(self.enqueue(2))

    def test_interruption_retains_pending_work_and_committed_slot(self):
        self.enqueue(1)
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            with STORE.next_analysis():
                raise RuntimeError("interrupted")
        self.assertEqual(self.sql("SELECT status FROM hok.battle_analysis_queue")[0]["status"], "pending")
        with STORE.next_analysis() as work:
            self.assertIsNone(work)
        self.release_slot()
        with STORE.next_analysis() as work:
            work[1](payload={})
        self.assertEqual(self.sql("SELECT status FROM hok.battle_analyses")[0]["status"], "empty")
        self.assertEqual(self.sql("SELECT game_seq FROM hok.battle_analysis_queue"), [])

    def test_save_and_queue_removal_roll_back_together(self):
        self.enqueue(1)
        with self.assertRaisesRegex(RuntimeError, "commit interrupted"):
            with STORE.next_analysis() as work:
                work[1](payload={"reportData": {}})
                raise RuntimeError("commit interrupted")
        self.assertEqual(self.sql("SELECT game_seq FROM hok.battle_analyses"), [])
        self.assertEqual(self.sql("SELECT status FROM hok.battle_analysis_queue"), [{"status": "pending"}])
        with STORE.next_analysis() as work:
            self.assertIsNone(work)
        self.release_slot()
        with STORE.next_analysis() as work:
            work[1](payload=[])
        self.assertEqual(self.sql("SELECT status FROM hok.battle_analyses")[0]["status"], "empty")


if __name__ == "__main__":
    unittest.main()

"""Concurrent exports must preserve complete files, players, and business dates."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from tools.debugger import import_project_module

FILES = import_project_module('glorybond.storage.files')
DATABASE = import_project_module('glorybond.storage.database')
PLAYER = import_project_module('glorybond.features.game.player_data')


class HistoryConcurrencyTests(unittest.TestCase):
    def test_overlapping_partial_exports_preserve_players_and_newest_observation(self):
        with tempfile.TemporaryDirectory() as root, patch.object(FILES, 'data_root', root), \
             patch.object(DATABASE, 'read_history_date', return_value=[]), \
             patch.object(FILES, '_sync_postgres_archive', return_value=False):
            barrier = threading.Barrier(8)
            def write(index):
                barrier.wait(timeout=5)
                FILES.write_daily_history_export('2026-12-11', [
                    {'key': str(index), 'collected_at': index + 10, 'today_num': index},
                    {'key': 'shared', 'collected_at': index + 10, 'today_num': index},
                ])
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(write, range(8)))
            FILES.write_daily_history_export('2026-12-11', [{'key': 'shared', 'today_num': -1}])
            data = {row['key']: row for row in FILES.read_history_date('2026-12-11')}
            self.assertEqual(len(data), 9)
            self.assertEqual(data['shared']['today_num'], 7)

    def test_readers_never_see_partial_json_and_failed_write_preserves_previous(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'artifact.json'
            FILES.writerl(path, {'value': 'old'})
            writing, proceed = threading.Event(), threading.Event()
            def slow_dump(value, file, **kwargs):
                file.write('{')
                file.flush()
                writing.set()
                self.assertTrue(proceed.wait(timeout=5))
                raise OSError('disk full')
            with ThreadPoolExecutor(max_workers=1) as pool, patch.object(FILES.json, 'dump', side_effect=slow_dump):
                future = pool.submit(FILES.writerl, path, {'value': 'new'})
                self.assertTrue(writing.wait(timeout=5))
                self.assertEqual(json.loads(path.read_text()), {'value': 'old'})
                proceed.set()
                with self.assertRaisesRegex(OSError, 'disk full'):
                    future.result(timeout=5)
            self.assertEqual(json.loads(path.read_text()), {'value': 'old'})
            self.assertEqual(list(Path(root).glob('.json-*')), [])
            FILES.writerl(path, {'value': 'new'})
            self.assertEqual(json.loads(path.read_text()), {'value': 'new'})

    def test_player_lock_also_blocks_an_independent_process(self):
        with tempfile.TemporaryDirectory() as root, patch.object(FILES, 'data_root', root):
            code = '''
import sys
from tools.debugger import import_project_module
files = import_project_module('glorybond.storage.files')
files.data_root = sys.argv[1]
print('ready', flush=True)
with files.history_update_lock('player', 123):
    print('acquired', flush=True)
'''
            with FILES.history_update_lock('player', 123):
                child = subprocess.Popen([sys.executable, '-c', code, root], stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True)
                try:
                    self.assertEqual(child.stdout.readline().strip(), 'ready')
                    with self.assertRaises(subprocess.TimeoutExpired):
                        child.communicate(timeout=.2)
                except BaseException:
                    child.kill()
                    child.communicate()
                    raise
            stdout, stderr = child.communicate(timeout=10)
            self.assertEqual(child.returncode, 0, stderr)
            self.assertIn('acquired', stdout)

    def test_collection_freezes_business_date_before_waiting(self):
        from datetime import datetime
        clock = [datetime(2026, 12, 11, 23, 55)]
        @contextmanager
        def lock(*args):
            clock[0] = datetime(2026, 12, 12, 3, 40)
            yield
        with patch.object(PLAYER.ztime, 'time_sul', side_effect=lambda: clock[0]), \
             patch.object(FILES, 'history_update_lock', side_effect=lock), \
             patch.object(PLAYER, '_wzry_data_impl', return_value={}) as collect:
            result = PLAYER.wzry_data('sample', target_userid=123)
        self.assertEqual(collect.call_args.args[4], '2026-12-11')
        self.assertEqual(result['snapshot_date'], '2026-12-11')
        self.assertIn('collected_at', result)

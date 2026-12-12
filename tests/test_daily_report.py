import io
import os
import hashlib
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image
from tools.debugger import import_project_module

REPORT = import_project_module('glorybond.features.game.daily_report')
DRAW = import_project_module('glorybond.rendering.gen_daily_report')
ZFILE = import_project_module('glorybond.storage.files')
ZAPI = import_project_module('glorybond.integrations.api')
STATIC = import_project_module('glorybond.config.settings')
PLAYER_DATA = import_project_module('glorybond.features.game.player_data')


class DailyReportTests(unittest.TestCase):
    def build(self, players, activity=None, failed=()):
        return REPORT.build_daily_report(players, [p['key'] for p in players], activity or {},
                                         report_date='2026-11-23', now=2000000000, failed=failed)

    def player(self, **kwargs):
        return {'key': 'alpha', 'nickname': 'Game Name', 'visible': True, 'today_num': 0,
                'star_up': 0, 'details': [], **kwargs}

    def test_peak_changes_all_modes_and_last_saved_time(self):
        details = [
            {'MapType': -1, 'PeakGradeBeforeGame': 1500, 'PeakGradeAfterGame': 1540, 'GameTime_Timestamp': 1999990000},
            {'MapType': -1, 'PeakGradeBeforeGame': 1540, 'PeakGradeAfterGame': 1520, 'GameTime_Timestamp': 1999995000},
            {'MapType': 0, 'GameTime_Timestamp': 1999998000},
            {'MapType': 1, 'GameTime_Timestamp': 2000000100},
        ]
        row = self.build([self.player(details=details, today_num=3, star_up=-2)],
                         {'alpha': {'last_game_epoch': 1999999000}})['rows'][0]
        self.assertEqual((row['peak'], row['stars'], row['games']), (20, -2, 3))
        self.assertEqual(row['last'], 1999999000)
        self.assertEqual(row['name'], 'Game Name')

    def test_hidden_missing_and_unavailable_fields_never_become_zero(self):
        hidden = self.build([self.player(visible=False, today_num=99, star_up=20)])['rows'][0]
        self.assertEqual(hidden['status'], '战绩隐藏')
        self.assertEqual([hidden[k] for k in ('peak', 'games', 'stars', 'last')], [None]*4)
        missing = self.build([self.player(profile_available=False, details=[{'MapType': -1}])])['rows'][0]
        self.assertIsNone(missing['peak'])
        self.assertIsNone(missing['stars'])
        failed = self.build([self.player(today_num=10)], failed=['alpha'])['rows'][0]
        self.assertIsNone(failed['games'])
        self.assertEqual(failed['status'], '查询失败')

    def test_no_games_keeps_zero_and_previous_activity(self):
        report = self.build([self.player()], {'alpha': {'last_game_epoch': 1900000000}})
        row = report['rows'][0]
        self.assertEqual((row['games'], row['peak'], row['stars']), (0, 0, 0))
        self.assertEqual(row['last'], 1900000000)

    def test_current_peak_and_rank_use_profile_not_daily_changes_or_old_battles(self):
        row = self.build([self.player(peak_score='1820', rank_name='荣耀王者', rank_star=53,
                                      star_up=-2, details=[{'MapType': -1,
                                          'PeakGradeBeforeGame': 1700, 'PeakGradeAfterGame': 1720}])])['rows'][0]
        self.assertEqual((row['peak_score'], row['current_rank']), (1820, '荣耀王者 53星'))
        self.assertEqual((row['peak'], row['stars']), (20, -2))
        for state, failed in (({'profile_available': False}, ()), ({'visible': False}, ()), ({}, ('alpha',))):
            row = self.build([self.player(peak_score=1820, rank_name='最强王者', rank_star=0,
                                          **state)], failed=failed)['rows'][0]
            self.assertIsNone(row['peak_score'])
            self.assertIsNone(row['current_rank'])
        row = self.build([self.player(peak_score=0, rank_name='最强王者', rank_star=0)])['rows'][0]
        self.assertEqual((row['peak_score'], row['current_rank']), (0, '最强王者 0星'))

    def test_missing_or_invalid_current_score_and_rank_remain_unknown(self):
        for value in (None, -1, True, 'invalid', '1200.5', {}, []):
            row = self.build([self.player(peak_score=value, rank_name='最强王者', rank_star=value)])['rows'][0]
            self.assertIsNone(row['peak_score'])
            self.assertIsNone(row['current_rank'])
            self.assertIsNone(PLAYER_DATA._profile_peak_score({'head': {'mods': [{'modId': 702, 'content': value}]}}))
        self.assertIsNone(PLAYER_DATA._profile_peak_score({'head': {'mods': []}}))
        self.assertEqual(PLAYER_DATA._profile_peak_score({'head': {'mods': [{'modId': 702, 'content': '1820'}]}}), 1820)

    def test_last_offline_uses_current_profile_independently_of_last_match_and_online_state(self):
        row = self.build([self.player(last_offline_timestamp=1700000000,
                                     gaming_info={'in_game': True})],
                         {'alpha': {'last_game_epoch': 1999999000}})['rows'][0]
        self.assertEqual(row['last_offline'], 1700000000)
        self.assertEqual(row['last'], 1999999000)

    def test_offline_missing_invalid_stale_failed_or_hidden_never_falls_back_to_match_time(self):
        for value in (None, 0, -1, True, '1700000000', 1700000000.5, 2000000001,
                      1700000000000, 10**30, [], {}):
            with self.subTest(value=value):
                row = self.build([self.player(last_offline_timestamp=value)],
                                 {'alpha': {'last_game_epoch': 1999999000}})['rows'][0]
                self.assertIsNone(row['last_offline'])
        for state, failed in (({'profile_available': False}, ()), ({'visible': False}, ()), ({}, ('alpha',))):
            row = self.build([self.player(last_offline_timestamp=1700000000, **state)], failed=failed)['rows'][0]
            self.assertIsNone(row['last_offline'])

    def test_avatar_cache_needs_only_first_download(self):
        stream = io.BytesIO()
        Image.new('RGB', (8, 8), 'red').save(stream, format='PNG')
        with tempfile.TemporaryDirectory() as cache, \
             patch.object(STATIC, 'battle_image_cache_path', cache), \
             patch.object(ZAPI, 'wzry_battle_image_bytes', return_value=stream.getvalue()) as download:
            REPORT._avatar('https://example.invalid/avatar/test')
            # Unknown hosts are never used as avatar download targets.
            download.assert_not_called()
            REPORT._avatar('https://thirdqq.qlogo.cn/avatar/test')
            REPORT._avatar('https://thirdqq.qlogo.cn/avatar/test')
            download.assert_called_once()

    def test_render_empty_hidden_long_names_and_aligned_days_without_platform_fonts(self):
        for players in ([], [self.player(visible=False)],
                        [self.player(nickname='◽一个足够长的游戏昵称用于验证列宽◽')]):
            report = self.build(players, {'alpha': {'last_game_epoch': 1000000000}})
            image = DRAW.render_daily_report(report, {'alpha': Image.new('RGB', (20, 20), 'red')})
            self.assertEqual(image.width, 1600)
            self.assertGreater(image.height, 500)
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
        with tempfile.TemporaryDirectory() as root, patch.object(ZFILE, 'temp_path', root):
            first = ZFILE.save_daily_report_image(image)
            second = ZFILE.save_daily_report_image(image)
            self.assertNotEqual(first, second)
            self.assertTrue(Path(first).is_file())

    def test_expired_avatar_refresh_failure_keeps_cached_image(self):
        stream = io.BytesIO()
        Image.new('RGB', (8, 8), 'blue').save(stream, format='PNG')
        url = 'https://thirdqq.qlogo.cn/avatar/test'
        with tempfile.TemporaryDirectory() as cache, patch.object(STATIC, 'battle_image_cache_path', cache):
            path = Path(cache) / (hashlib.sha256(url.encode()).hexdigest() + '.img')
            path.write_bytes(stream.getvalue())
            os.utime(path, (1, 1))
            with patch.object(ZAPI, 'wzry_battle_image_bytes', side_effect=RuntimeError('offline')) as download:
                image = REPORT._avatar(url)
                self.assertEqual(image.getpixel((0, 0)), (0, 0, 255, 255))
                download.assert_called_once()

    def test_corrupt_cache_is_replaced_with_valid_image(self):
        stream = io.BytesIO()
        Image.new('RGB', (8, 8), 'blue').save(stream, format='PNG')
        url = 'https://thirdqq.qlogo.cn/avatar/test'
        with tempfile.TemporaryDirectory() as cache, patch.object(STATIC, 'battle_image_cache_path', cache), \
             patch.object(ZAPI, 'wzry_battle_image_bytes', return_value=stream.getvalue()) as download:
            path = Path(cache) / (hashlib.sha256(url.encode()).hexdigest() + '.img')
            path.write_bytes(b'incomplete')
            self.assertEqual(REPORT._avatar(url).size, (8, 8))
            self.assertEqual(REPORT._avatar(url).size, (8, 8))
            download.assert_called_once()


if __name__ == '__main__':
    unittest.main()

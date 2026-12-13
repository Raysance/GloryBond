"""Lineup projection, ordering, atomic deduplication and real receipt states."""
import asyncio
import copy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from glorybond.features.game.watch_lineup import prepare_watch_lineup, available_metric_score
from glorybond.storage import watch_lineups as store
from tools.debugger import import_project_module

try:
    import fakeredis
except ImportError:
    fakeredis = None

with patch('nonebot.get_driver', return_value=SimpleNamespace(on_startup=lambda fn: fn)):
    sender = import_project_module('glorybond.apps.qq.message_sender')
handler = import_project_module('glorybond.apps.qq.handlers.live_watch')
business = import_project_module('glorybond.features.game.watch_lineup')


class LineupProjectionTests(unittest.TestCase):
    def test_preserves_visible_fields_and_omits_credentials_and_identifiers(self):
        raw = {'battleID': 'example-battle', 'mapName': '排位赛', 'stream_url': 'SECRET', 'camp1': [
            {'roleId': 22, 'userId': 123, 'heroId': 107, 'heroName': '赵云',
             'heroUrl': 'https://game.gtimg.cn/hero.jpg', 'heroIcon': 'https://game.gtimg.cn/icon.jpg',
             'roleInfo': {'roleName': '未授权游戏信息', 'roleIcon': 'https://q.qlogo.cn/avatar',
                          'roleJobIcon': 'https://game.gtimg.cn/jungle.png'}}], 'camp2': [{}]}
        before = copy.deepcopy(raw)
        data = prepare_watch_lineup(raw, role_id=22)
        first = data['teams'][0]['players'][0]
        self.assertEqual(first['name'], '未授权游戏信息')
        self.assertEqual(first['hero_name'], '赵云')
        self.assertTrue(first['is_target'])
        self.assertIsNone(data['teams'][1]['players'][0]['name'])
        self.assertEqual(raw, before)
        self.assertNotIn('SECRET', str(data))
        self.assertNotIn('userId', str(data))
        self.assertNotIn('roleId', str(data))

    def test_missing_lineup_or_identity_is_not_fabricated(self):
        for raw in (None, {}, {'battleID': 'b'}, {'camp1': [{}]}):
            self.assertIsNone(prepare_watch_lineup(raw, role_id=22))
        data = prepare_watch_lineup({'battleID': 'b', 'camp1': [
            {'roleId': 12, 'userId': 22, 'heroIcon': 'http://127.0.0.1/private'}]}, role_id=22)
        self.assertFalse(data['teams'][0]['players'][0]['is_target'])
        self.assertIsNone(data['teams'][0]['players'][0]['hero_icon'])
        with self.assertRaises(ValueError):
            prepare_watch_lineup({'battleID': 'b', 'camp1': [{}] * 11}, role_id=22)

    def test_single_response_fields_preserve_zero_and_unknown_without_supplement_queries(self):
        raw = {'battleID': 'b', 'camp1': [{}], 'camp2': [
            {'roleId': 22, 'heroName': '英雄', 'heroFightValue': 0, 'win': '12', 'lost': 0,
             'winRate': '100%', 'roleInfo': {'roleName': '目标'}}]}
        data = prepare_watch_lineup(raw, role_id=22)
        first, target = (team['players'][0] for team in data['teams'])
        self.assertIsNone(first['hero_power'])
        self.assertEqual(target['hero_power'], 0)
        self.assertEqual((target['wins'], target['losses'], target['win_rate']), (12, 0, 1))
        from glorybond.rendering import gen_battle_power as renderer
        from glorybond.storage import files
        from glorybond.integrations import camp
        with patch.object(files, 'load_watch_lineup_images', return_value={}), \
             patch.object(files, 'save_watch_lineup_image', return_value='/tmp/lineup.png'), \
             patch.object(renderer, 'render_lineup', wraps=renderer.render_lineup) as render, \
             patch.object(camp, 'query', side_effect=AssertionError('No supplemental request')):
            self.assertEqual(business.render_watch_lineup_file(data), '/tmp/lineup.png')
        ours, theirs = render.call_args.args[0]
        self.assertEqual((ours[0]['name'], ours[0]['games']), ('目标', 12))
        self.assertEqual(render.call_args.kwargs['labels'], ('我方', '对方'))
        self.assertIsNotNone(ours[0]['score'])
        self.assertIsNone(theirs[0]['score'])
        self.assertIsNone(theirs[0]['games'])
        self.assertNotIn("score", target)
        for player in ours + theirs:
            for field in ('singleLevel', 'totalCnt', 'mvpCnt', 'powerNum', 'isAuth', 'roleId', 'userId'):
                self.assertNotIn(field, player)

    def test_color_score_uses_only_available_metrics(self):
        row = dict(hero_power=None, wins=None, losses=None, win_rate=None)
        self.assertIsNone(available_metric_score(row))
        self.assertEqual(available_metric_score({**row, 'win_rate': .7}), 70)
        self.assertEqual(available_metric_score({**row, 'hero_power': 0}), 0)
        self.assertIsNone(available_metric_score({**row, 'wins': 100}))
        self.assertGreater(available_metric_score({**row, 'hero_power': 10000}),
                           available_metric_score({**row, 'hero_power': 1000}))

    def test_lineup_retains_member_flag_without_ids_or_fabricated_power(self):
        from glorybond.rendering import battle_cards as ui
        from glorybond.storage import files

        raw = {'battleID': 'live-only', 'camp1': [{'roleId': 91, 'heroFightValue': 0}], 'camp2': []}
        with patch.object(ui.settings, 'extra_roleidlist', {'test': '91'}):
            data = prepare_watch_lineup(raw, role_id=88)
        self.assertTrue(data['teams'][0]['players'][0]['is_member'])
        self.assertNotIn('roleId', str(data))
        with (
            patch.object(files, 'load_watch_lineup_images', return_value={}),
            patch.object(files, 'save_watch_lineup_image') as save,
            patch.object(ui.Card, 'gauge', autospec=True) as gauge,
            patch.object(ui.Card, 'text', autospec=True) as text,
        ):
            business.render_watch_lineup_file(data)
        self.assertEqual(save.call_args.args[0].width, 1200)
        labels = {call.args[3] for call in text.call_args_list}
        self.assertTrue({'阵营1', '阵营2', '英雄战力', '英雄场次', '英雄胜率', '0', '—'} <= labels)
        self.assertFalse({'个人底蕴', '总MVP率', '我方', '对方', 'GameSeq live-only'} & labels)
        gauge.assert_not_called()

    def test_response_artwork_can_use_other_public_cdn_hosts(self):
        row = prepare_watch_lineup({'battleID': 'b', 'camp1': [
            {'heroIcon': 'https://cdn.example.com/custom_wzry_E1/107.jpg'}]}, role_id=22)['teams'][0]['players'][0]
        self.assertEqual(row['hero_icon'], 'https://cdn.example.com/custom_wzry_E1/107.jpg')

    def test_invalid_metrics_remain_blank(self):
        for value in (True, 'NaN', 'inf', -1, {}, ''):
            raw = {'battleID': 'b', 'camp1': [{'win': value, 'lost': value,
                    'heroFightValue': value, 'winRate': value}]}
            row = prepare_watch_lineup(raw, role_id=22)['teams'][0]['players'][0]
            for key in ('wins', 'losses', 'hero_power', 'win_rate'):
                self.assertIsNone(row[key], (key, value))

    def test_previous_lineup_skips_render_and_new_card_uses_atomic_queue(self):
        event = SimpleNamespace(group_id=123, user_id=456)
        data = {'battle_id': 'b'}
        with patch.object(sender, 'watch_lineup_queued', return_value=True), \
             patch.object(business, 'render_watch_lineup_file') as render:
            self.assertFalse(handler.send_watch_lineup(data, event=event))
            render.assert_not_called()
        with patch.object(sender, 'watch_lineup_queued', return_value=False), \
             patch.object(business, 'render_watch_lineup_file', return_value='/tmp/lineup.png'), \
             patch.object(sender, 'add_watch_lineup_msg', return_value=True) as enqueue:
            self.assertTrue(handler.send_watch_lineup(data, event=event))
            enqueue.assert_called_once_with('b', '/tmp/lineup.png', event=event)


@unittest.skipUnless(fakeredis, 'Install the optional fakeredis[lua] test dependency')
class LineupDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from glorybond import runtime
        self.db = fakeredis.FakeRedis()
        patcher = patch.object(runtime, 'redis_deamon', self.db)
        patcher.start(); self.addCleanup(patcher.stop)
        self.event = SimpleNamespace(group_id=123, user_id=456)

    def payload(self):
        from glorybond.config.settings import REDIS_KEY_MESSAGE_OUTBOUND_QUEUE
        return json.loads(self.db.rpop(REDIS_KEY_MESSAGE_OUTBOUND_QUEUE))

    def test_dedup_is_per_bot_conversation_and_battle_with_expiry(self):
        self.assertTrue(sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=self.event))
        self.assertFalse(sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=self.event))
        payload = self.payload()
        key = payload['watch_lineup_key']
        self.assertGreater(self.db.ttl(key), 86300)
        self.assertTrue(self.db.get(key).startswith(b'queued:'))
        self.assertTrue(sender.add_watch_lineup_msg('battle-b', '/tmp/card.png', event=self.event))
        self.assertTrue(sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=SimpleNamespace(user_id=123)))
        other = SimpleNamespace(group_id=789, user_id=456)
        self.assertTrue(sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=other))
        self.assertNotEqual(store.lineup_key(bot_id=1, channel='group', recipient=123, battle_id='battle-a'),
                            store.lineup_key(bot_id=2, channel='group', recipient=123, battle_id='battle-a'))

    def test_queue_failure_does_not_reserve_battle(self):
        from glorybond.config.settings import REDIS_KEY_MESSAGE_OUTBOUND_QUEUE
        self.db.set(REDIS_KEY_MESSAGE_OUTBOUND_QUEUE, 'wrong-type')
        with self.assertRaises(Exception):
            sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=self.event)
        self.assertFalse(sender.watch_lineup_queued('battle-a', event=self.event))

    async def test_receipts_are_separate_and_unknown_send_is_not_replayed(self):
        sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=self.event)
        payload = self.payload()
        bot = SimpleNamespace(send_group_msg=AsyncMock(side_effect=TimeoutError('SECRET')))
        with patch.object(sender, '_automation_before_send', new=AsyncMock(side_effect=lambda p: p)), \
             patch.object(sender, '_automation_sent', new=AsyncMock()), \
             patch.object(sender, '_record_task_receipt', new=AsyncMock()):
            with self.assertRaises(TimeoutError):
                await sender._send_queued_message(bot, payload)
        self.assertTrue(self.db.get(payload['watch_lineup_key']).startswith(b'unknown:'))
        self.assertFalse(sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=self.event))
        bot.send_group_msg.assert_awaited_once()

    def test_definite_failure_allows_explicit_retry_but_old_receipt_cannot_overwrite_it(self):
        sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=self.event)
        first = self.payload()
        store.record_outcome(first, 'failed')
        self.assertTrue(sender.add_watch_lineup_msg('battle-a', '/tmp/card.png', event=self.event))
        second = self.payload()
        store.record_outcome(first, 'sent')
        self.assertEqual(self.db.get(second['watch_lineup_key']), ('queued:' + second['delivery_id_internal']).encode())
        sender._record_watch_lineup_outcome(second, result={'message_id': 77})
        self.assertTrue(self.db.get(second['watch_lineup_key']).startswith(b'sent:'))

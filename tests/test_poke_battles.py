"""QQ receipt activation, conversation isolation and one-shot power delivery."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from nonebot.adapters.onebot.v11 import MessageSegment
from tools.debugger import import_project_module
from tests.test_daily_report_delivery import handler

try:
    import fakeredis
except ImportError:
    fakeredis = None

store = import_project_module('glorybond.storage.poke_battles')
runtime = import_project_module('glorybond.runtime')
facade = import_project_module('glorybond.features.facade')
reports = import_project_module('glorybond.apps.qq.handlers.player_reports')
poke = import_project_module('glorybond.apps.qq.handlers.poke')
with patch('nonebot.get_driver', return_value=SimpleNamespace(on_startup=lambda fn: fn)):
    sender = import_project_module('glorybond.apps.qq.message_sender')

PARAMS = dict(gameSvrId='3', relaySvrId='-2147483647', gameseq='12345', pvptype=1)
REFERENCE = {**PARAMS, 'roleid': 22}


@unittest.skipUnless(fakeredis, 'Install fakeredis[lua] for poke state tests')
class PokeBattleStateTests(unittest.TestCase):
    def setUp(self):
        self.server = fakeredis.FakeServer()
        self.db = fakeredis.FakeRedis(server=self.server)
        active = patch.object(runtime, 'redis_deamon', self.db)
        active.start(); self.addCleanup(active.stop)

    def test_scope_isolation_and_restart_preserve_only_delivered_reference(self):
        store.record_sent(1, 'group', 8, REFERENCE, 12)
        store.record_sent(1, 'private', 8, {**REFERENCE, 'gameseq': '54321'}, 13)
        for scope in ((2, 'group', 8), (1, 'group', 9), (1, 'private', 9)):
            self.assertEqual(store.claim(*scope), {'kind': 'none'})
        with patch.object(runtime, 'redis_deamon', fakeredis.FakeRedis(server=self.server)):
            self.assertEqual(store.claim(1, 'group', 8), {'kind': 'battle', 'reference': REFERENCE})
            self.assertEqual(store.claim(1, 'private', 8)['reference']['gameseq'], '54321')

    def test_concurrent_pokes_consume_once_and_receipt_replay_cannot_rearm(self):
        store.record_sent(1, 'group', 8, REFERENCE, 12)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: store.claim(1, 'group', 8), range(16)))
        self.assertEqual([result['kind'] for result in results].count('battle'), 1)
        self.assertEqual([result['kind'] for result in results].count('cooldown'), 15)
        self.assertFalse(store.record_sent('1', 'group', '8', REFERENCE, '12'))
        self.assertEqual(store.claim(1, 'group', 8), {'kind': 'cooldown'})
        self.db.delete(store._scope_key(1, 'group', 8) + ':cooldown')
        self.assertEqual(store.claim(1, 'group', 8), {'kind': 'none'})

    def test_latest_successful_delivery_replaces_reference_without_renewing_duplicate_ttl(self):
        store.record_sent(1, 'group', 8, REFERENCE, 12)
        key = store._scope_key(1, 'group', 8)
        self.assertGreater(self.db.ttl(key), 1700)
        self.db.expire(key, 10)
        store.record_sent(1, 'group', 8, REFERENCE, 12)
        self.assertLessEqual(self.db.ttl(key), 10)
        latest = {**REFERENCE, 'gameseq': '54321'}
        store.record_sent(1, 'group', 8, latest, 13)
        store.record_sent(1, 'group', 8, REFERENCE, 12)
        self.assertEqual(store.claim(1, 'group', 8)['reference'], latest)
        store.record_sent(1, 'group', 8, REFERENCE, 14)
        self.db.expire(key, 0)
        self.db.delete(key + ':cooldown')
        self.assertEqual(store.claim(1, 'group', 8), {'kind': 'none'})

    def test_saved_client_games_preserve_signed_ids_and_only_allow_detail_arguments(self):
        saved = dict(gameSvrId='', relaySvrId='', gameseq='-9223372036854775806', pvptype=0, roleid=22)
        self.assertEqual(store.normalize_reference({**saved, 'with_ai_analysis': True}), saved)
        for invalid in ({**REFERENCE, 'roleid': None}, {**REFERENCE, 'gameseq': False},
                        {**REFERENCE, 'gameSvrId': ''}, {**REFERENCE, 'roleid': '0'}):
            with self.assertRaises(ValueError):
                store.record_sent(1, 'group', 8, invalid, 12)
        self.assertEqual(store.claim(1, 'group', 8), {'kind': 'none'})


@unittest.skipUnless(fakeredis, 'Install fakeredis[lua] for receipt tests')
class PokeBattleDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakeredis.FakeRedis()
        for active in (patch.object(runtime, 'redis_deamon', self.db),
                       patch.object(runtime, 'MessageQueue', self.db),
                       patch.object(runtime, 'repair', False), patch.object(runtime, 'RTMPStatus', False)):
            active.start(); self.addCleanup(active.stop)
        self.bot = SimpleNamespace(self_id='1', send_group_msg=AsyncMock(return_value={'message_id': 12}),
                                   send_private_msg=AsyncMock(return_value={'message_id': 13}))
        self.event = SimpleNamespace(self_id=1, target_id=1, group_id=8, user_id=9, get_user_id=lambda: '9')

    def queued(self):
        from glorybond.config.settings import REDIS_KEY_MESSAGE_OUTBOUND_QUEUE
        payloads = []
        while raw := self.db.rpop(REDIS_KEY_MESSAGE_OUTBOUND_QUEUE):
            payloads.append(json.loads(raw))
        return payloads

    async def assert_delivered_poke(self, payload):
        self.assertEqual(store.claim(1, 'group', 8), {'kind': 'none'})
        await sender._send_queued_message(self.bot, payload, observe=False)
        with patch.object(facade, 'battle_power_process', return_value=('底蕴', '/tmp/power.png', None, {})) as power, \
             patch.object(poke, '_text_reply') as text:
            result = await poke.group_poke_reply(self.event)
        power.assert_called_once_with(**REFERENCE, spoiler_info={}, with_ai_analysis=False)
        self.assertEqual((result['kind'], result['image_path']), ('battle', '/tmp/power.png'))
        self.assertEqual(await poke.group_poke_reply(self.event), {'kind': 'none'})
        text.assert_not_called()

    async def test_normal_report_arms_only_after_detail_message_receipt(self):
        summary = {'text': '今日战绩', 'battle_params': PARAMS, 'battle_roleid': 22}
        error = Mock()
        with patch.object(reports, 'single_summary_reply', return_value=summary), \
             patch.object(facade, 'btldetail_process', return_value=('戳一戳 来评估两方实力', '/tmp/battle.png', '排位赛')):
            await handler('src/glorybond/apps/qq/events.py', 'f_single', dict(
                add_msg=sender.add_msg, log_message=Mock(), add_group_poke_task=Mock(), report_exception=error))(
                    self.bot, self.event)
        error.assert_not_called()
        summary_payload, battle_payload = self.queued()
        await sender._send_queued_message(self.bot, summary_payload, observe=False)
        self.assertNotIn('poke_battle', summary_payload)
        await self.assert_delivered_poke(battle_payload)

    async def test_web_share_carries_reference_through_queue_to_power(self):
        error = Mock()
        scope = dict(dmc=SimpleNamespace(redis_deamon_share_btl=SimpleNamespace(rpop=lambda key: json.dumps(REFERENCE))),
            REDIS_KEY_BATTLE_SHARE_QUEUE='share', asyncio=asyncio, json=json, MessageSegment=MessageSegment,
            add_msg=sender.add_msg, confs={'QQBot': {'group_qid': 8}}, report_exception=error)
        with patch.object(facade, 'btldetail_process', return_value=('网页分享', '/tmp/battle.png', '排位赛')):
            await handler('src/glorybond/apps/qq/scheduler.py', 'run_web_shared_btls_processor', scope)()
        error.assert_not_called()
        payload, = self.queued()
        self.assertIn('戳一戳 来评估两方实力', payload['content'])
        await self.assert_delivered_poke(payload)

    async def test_unknown_failed_and_cancelled_delivery_cannot_arm_poke(self):
        payload = sender._message_payload('报告', msg_type='group', to_id=8, poke_battle=REFERENCE)
        self.bot.send_group_msg.return_value = {}
        await sender._send_queued_message(self.bot, payload, observe=False)
        self.bot.send_group_msg.side_effect = RuntimeError('QQ failure')
        with self.assertRaises(RuntimeError):
            await sender._send_queued_message(self.bot, payload, observe=False)
        with patch.object(sender, '_chat_reply_cancelled', return_value=True):
            await sender._send_queued_message(self.bot, payload, observe=False)
        self.assertEqual(self.bot.send_group_msg.await_count, 2)
        self.assertEqual(store.claim(1, 'group', 8), {'kind': 'none'})

    async def test_private_delivery_and_state_failure_never_resend_qq_message(self):
        payload = sender._message_payload('报告', msg_type='private', to_id=9, poke_battle=REFERENCE)
        await sender._send_queued_message(self.bot, payload, observe=False)
        self.assertEqual(store.claim(1, 'group', 9), {'kind': 'none'})
        self.assertEqual(store.claim(1, 'private', 9)['reference'], REFERENCE)
        with patch.object(store, 'record_sent', side_effect=RuntimeError('Redis failure')), \
             patch.object(sender, '_report_delivery_error') as diagnostic:
            await sender._send_queued_message(self.bot, payload, observe=False)
        self.assertEqual(self.bot.send_private_msg.await_count, 2)
        diagnostic.assert_called_once()


if __name__ == '__main__':
    unittest.main()

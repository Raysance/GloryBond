import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tools.debugger import import_project_module


POKE = import_project_module("glorybond.apps.qq.handlers.poke")
STORE = import_project_module("glorybond.storage.poke_battles")
FUNCS = import_project_module("glorybond.features.facade")
GEN = import_project_module("glorybond.rendering.gen_emoji_image")


class EventStub:
    target_id = 10
    self_id = 10

    def get_user_id(self):
        return "10001"


class PokeEventHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.saved = {
            name: getattr(POKE.dmc, name)
            for name in (
                "repair", "RTMPStatus", "EmojiImageProb",
            )
        }
        POKE.dmc.repair = False
        POKE.dmc.RTMPStatus = False
        POKE.dmc.EmojiImageProb = 0
        claim = patch.object(STORE, "claim", return_value={"kind": "none"})
        self.claim = claim.start()
        self.addCleanup(claim.stop)
        context = patch.object(FUNCS, "poke_chat_context", return_value=[])
        self.context = context.start()
        self.addCleanup(context.stop)
        recent = patch.object(FUNCS, "recent_poke_topics", return_value=[])
        self.recent = recent.start()
        self.addCleanup(recent.stop)
        record = patch.object(FUNCS, "record_poke_topic")
        self.record = record.start()
        self.addCleanup(record.stop)
        service = patch.object(POKE.dmc, "qq_agent_service", None)
        service.start()
        self.addCleanup(service.stop)

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(POKE.dmc, name, value)

    async def test_ignores_poke_targeting_another_user(self):
        event = EventStub()
        event.target_id = 20
        self.assertEqual(await POKE.group_poke_reply(event), {"kind": "none"})

    async def test_repair_mode_returns_blocked_result(self):
        POKE.dmc.repair = True
        self.assertEqual(await POKE.group_poke_reply(EventStub()), {"kind": "blocked"})

    async def test_cooldown_suppresses_reply(self):
        self.claim.return_value = {"kind": "cooldown"}
        self.assertEqual(await POKE.group_poke_reply(EventStub()), {"kind": "none"})

    async def test_pending_battle_precedes_greeting_and_image_generation_in_its_scope(self):
        reference = dict(gameSvrId="3", relaySvrId="-2147483647", gameseq="12345", pvptype=1, roleid=22)
        self.claim.return_value = {"kind": "battle", "reference": reference}
        for group in (None, 200):
            event = EventStub()
            event.group_id = group
            with patch.object(FUNCS, "battle_power_process", return_value=("底蕴", "/tmp/power.png", None, {})) as power, \
                 patch.object(POKE, "_text_reply") as text, patch.object(POKE.random, "random") as random:
                result = await POKE.group_poke_reply(event)
            self.assertEqual((result["kind"], result["text"], result["image_path"]), ("battle", "底蕴", "/tmp/power.png"))
            self.assertFalse(result["with_ai_analysis"])
            self.claim.assert_called_with(10, "group" if group else "private", group or "10001")
            power.assert_called_once_with(**reference, spoiler_info={}, with_ai_analysis=False)
            text.assert_not_called()
            random.assert_not_called()

    async def test_state_and_power_failures_never_fall_through_to_random_interaction(self):
        with patch.object(POKE, "_text_reply") as text, patch.object(POKE.random, "random") as random:
            self.claim.side_effect = RuntimeError("state unavailable")
            self.assertEqual((await POKE.group_poke_reply(EventStub()))["kind"], "error")
            self.claim.side_effect = None
            self.claim.return_value = {"kind": "battle", "reference": {"gameseq": "123"}}
            with patch.object(FUNCS, "battle_power_process", side_effect=RuntimeError("power unavailable")):
                self.assertEqual((await POKE.group_poke_reply(EventStub()))["kind"], "error")
            text.assert_not_called()
            random.assert_not_called()

    async def test_live_screenshot_keeps_priority_without_consuming_pending_battle(self):
        with patch.object(POKE.dmc, "RTMPStatus", True), \
             patch.object(POKE.dmc, "RTMPListener", SimpleNamespace(screenshot=lambda: False)):
            self.assertEqual((await POKE.group_poke_reply(EventStub()))["text"], "最快10秒ob一次")
        self.claim.assert_not_called()

    async def test_successful_emoji_generation_keeps_the_original_group_scope(self):
        POKE.dmc.EmojiImageProb = 1
        event = EventStub()
        event.group_id = 200
        with patch.object(POKE.random, "random", side_effect=[0.5, 0.0]), \
             patch.object(GEN, "generate_user_emoji_image", return_value={"image_path": "/tmp/emoji.png"}) as generate, \
             patch.object(FUNCS, "generate_poke_reply") as text:
            self.assertEqual(await POKE.group_poke_reply(event), {"kind": "image", "image_path": "/tmp/emoji.png"})
        generate.assert_called_once_with(user_qid="10001", group_id=200)
        text.assert_not_called()

    async def test_missing_templates_fall_back_to_text_instead_of_sending_internal_error(self):
        POKE.dmc.EmojiImageProb = 1
        with patch.object(POKE.random, "random", side_effect=[0.5, 0.0]), \
             patch.object(GEN, "generate_user_emoji_image", side_effect=GEN.EmojiTemplatesUnavailable()), \
             patch.object(FUNCS, "generate_poke_reply", return_value={"topic": "测试话题", "text": "别戳啦。"}) as text, \
             patch.object(FUNCS, "qid2nick", return_value="示例玩家"), \
             self.assertLogs(POKE.__name__, level="WARNING"):
            self.assertEqual(await POKE.group_poke_reply(EventStub()), {"kind": "text", "text": "别戳啦。"})
        self.assertEqual(text.call_args.args[0], "示例玩家")

    async def test_other_generation_errors_keep_the_existing_diagnostics(self):
        POKE.dmc.EmojiImageProb = 1
        with patch.object(POKE.random, "random", side_effect=[0.5, 0.0]), \
             patch.object(GEN, "generate_user_emoji_image", side_effect=RuntimeError("provider unavailable")), \
             patch.object(FUNCS, "generate_poke_reply") as text:
            result = await POKE.group_poke_reply(EventStub())
        self.assertEqual(result["kind"], "error")
        self.assertEqual(result["text"], "emoji_gen_error: provider unavailable")
        self.assertIn("RuntimeError", result["traceback"])
        text.assert_not_called()

    async def test_eighty_percent_image_boundary_uses_one_draw(self):
        POKE.dmc.EmojiImageProb = .8
        for probability, expected in ((.799, "image"), (.8, "text"), (.99, "text")):
            with self.subTest(probability=probability), \
                 patch.object(POKE.random, "random", return_value=probability) as draw, \
                 patch.object(GEN, "generate_user_emoji_image", return_value={"image_path": "/tmp/emoji.png"}), \
                 patch.object(FUNCS, "generate_poke_reply", return_value={"topic": "测试话题", "text": "你来了。"}):
                result = await POKE.group_poke_reply(EventStub())
                self.assertEqual(result["kind"], expected)
                draw.assert_called_once()

    async def test_text_binds_event_time_group_and_current_user_role(self):
        event = EventStub()
        event.group_id, event.time = 200, 1234567890
        self.context.return_value = [{"speaker": "戳人者", "text": "晚饭还没吃。"}]
        role = {"selected": {"role_id": "assistant", "name": "助手"}, "preferences": {"length": "concise"}}
        roles = SimpleNamespace(manage=AsyncMock(return_value=role))
        with patch.object(POKE.dmc, "qq_agent_service", SimpleNamespace(roles=roles)), \
             patch.object(FUNCS, "generate_poke_reply", return_value={"topic": "测试话题", "text": "饭选好了吗？"}) as generate:
            result = await POKE.group_poke_reply(event)
        self.assertEqual(result, {"kind": "text", "text": "饭选好了吗？"})
        self.context.assert_called_once_with("10001", 200, as_of=1234567890)
        self.assertEqual(roles.manage.call_args.args[0].user_id, "10001")
        self.assertEqual(list(generate.call_args.args[2:]), [self.context.return_value, role, []])
        self.recent.assert_called_once_with(200, as_of=1234567890)
        self.record.assert_called_once_with(200, "测试话题", as_of=1234567890, source_message_ids=())

    async def test_recent_generations_are_available_for_variety_and_cache_failure_keeps_reply(self):
        self.recent.return_value = [{"timestamp": 1234, "topic": "刚生成过的话题"}]
        self.record.side_effect = RuntimeError("cache offline")
        with patch.object(FUNCS, "generate_poke_reply", return_value={"topic": "测试话题", "text": "另一个话题"}) as generate, \
             self.assertLogs(POKE.__name__, level="WARNING"):
            result = await POKE.group_poke_reply(EventStub())
        self.assertEqual(result, {"kind": "text", "text": "另一个话题"})
        self.assertEqual(generate.call_args.args[4], self.recent.return_value)

    async def test_variety_read_failure_preserves_available_chat_context(self):
        self.recent.side_effect = RuntimeError("cache offline")
        self.context.return_value = [{"text": "真实话题", "speaker": "戳人者"}]
        with patch.object(FUNCS, "generate_poke_reply", return_value={"topic": "话题", "text": "回复"}) as generate, \
             self.assertLogs(POKE.__name__, level="WARNING"):
            result = await POKE.group_poke_reply(EventStub())
        self.assertEqual(result["text"], "回复")
        self.assertEqual(generate.call_args.args[2], self.context.return_value)
        self.assertEqual(generate.call_args.args[4], [])

    async def test_context_failures_still_reply_without_invented_history(self):
        self.context.side_effect = RuntimeError("history offline")
        with patch.object(FUNCS, "generate_poke_reply", return_value={"topic": "测试话题", "text": "收到，戳一下就上线。"}) as generate, \
             self.assertLogs(POKE.__name__, level="WARNING"):
            self.assertEqual((await POKE.group_poke_reply(EventStub()))["kind"], "text")
        self.assertEqual(generate.call_args.args[2], [])

    async def test_text_provider_failure_uses_diagnostics_instead_of_raw_text(self):
        with patch.object(FUNCS, "generate_poke_reply", side_effect=RuntimeError("provider failed")):
            result = await POKE.group_poke_reply(EventStub())
        self.assertEqual(result["kind"], "error")
        self.assertIsInstance(result["error"], RuntimeError)
        self.record.assert_not_called()


if __name__ == "__main__":
    unittest.main()

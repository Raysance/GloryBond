import unittest
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.debugger import import_project_module


EVENT_RULES = import_project_module("glorybond.apps.qq.rules")
EVENT_INGRESS = import_project_module("glorybond.apps.qq.ingress")
ZFUNC = import_project_module("glorybond.features.facade")


class EventStub:
    def __init__(self, text):
        self.text = text

    def get_plaintext(self):
        return self.text

    def get_user_id(self):
        return "10001"


class EventRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_export_window_keeps_chat_commands_and_automation_available(self):
        from datetime import datetime
        clock = import_project_module('glorybond.time')
        tree = ast.parse(Path('src/glorybond/apps/qq/events.py').read_text())
        assignments = {target.id for node in tree.body if isinstance(node, ast.Assign)
                       for target in node.targets if isinstance(target, ast.Name)}
        self.assertNotIn('_sleep_blocked', assignments)
        with patch.object(clock, 'time_r', return_value=datetime(2026, 12, 12, 3, 25)), \
             patch.object(ZFUNC, 'automation_policy', return_value=SimpleNamespace(enabled=True)), \
             patch.object(ZFUNC, 'qid', {'sample': '10001'}), \
             patch.object(ZFUNC.dmc, 'repair', False):
            self.assertTrue(await EVENT_RULES.judge_to_me(EventStub('#查询')))
            private = EventStub('/你好')
            private.message_type = 'private'
            self.assertTrue(await EVENT_RULES.judge_direct_ai_request(private))
            self.assertTrue(ZFUNC.automation_owner_allowed({'owner_id': '10001'}, disabled=set()))
            self.assertFalse(ZFUNC.automation_owner_allowed({'owner_id': '10001'}, disabled={'10001'}))

    def test_clear_memory_only_matches_complete_commands_not_questions_about_the_feature(self):
        source = (Path(__file__).parents[1] / 'src/glorybond/apps/qq/events.py').read_text()
        tree = ast.parse(source)
        declaration = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                           and any(isinstance(target, ast.Name) and target.id == '_forget_me' for target in node.targets))
        self.assertEqual(declaration.func.id, 'on_fullmatch')
        commands = ast.literal_eval(declaration.args[0])
        for text, executes in [('#清除记忆', True), ('＃清除记忆', True),
                               ('#清除记忆怎么用？', False), ('#别清除记忆，先告诉我保存了什么', False),
                               ('#请介绍清除记忆这个功能', False)]:
            with self.subTest(text=text):
                self.assertEqual(text in commands, executes)

    async def test_hash_prefix_routes_to_bot(self):
        self.assertTrue(await EVENT_RULES.judge_to_me(EventStub("#查询")))
        self.assertTrue(await EVENT_RULES.judge_to_me(EventStub("＃查询")))
        self.assertFalse(await EVENT_RULES.judge_to_me(EventStub("普通聊天")))

    async def test_private_slash_reuses_direct_ai_route_and_skips_other_commands(self):
        for text in ("/查询我的时长和在线状态", "/#查询", "/##e", "/ https://b23.tv/example"):
            event = EventStub(text)
            event.message_type = "private"
            self.assertTrue(await EVENT_RULES.judge_direct_ai_request(event))
            self.assertTrue(await EVENT_RULES.judge_bot_addressed(event))
            self.assertFalse(await EVENT_RULES.judge_to_me(event))
            self.assertFalse(await EVENT_RULES.judge_super_command(event))
            self.assertFalse(await EVENT_RULES.judge_bili_share(event))
            with patch.object(ZFUNC, "get_battle_invisible_disabled_qids", return_value=["10001"]):
                self.assertTrue(await EVENT_RULES.judge_qid_blocked(event))
            event.message_type = "group"
            self.assertFalse(await EVENT_RULES.judge_direct_ai_request(event))
            self.assertFalse(await EVENT_RULES.judge_bot_addressed(event))

    def test_direct_and_hash_chat_share_the_same_handler(self):
        tree = ast.parse((Path(__file__).parents[1] / 'src/glorybond/apps/qq/events.py').read_text())
        handler = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'f_chat')
        self.assertEqual({decorator.func.value.id for decorator in handler.decorator_list}, {'_direct_chat', '_chat'})

    def mentioned(self, text, segments, *, to_me=False):
        event = EventStub(text)
        event.self_id = 10
        event.original_message = segments
        event.to_me = to_me
        return event

    async def test_direct_bot_mention_routes_to_ai_without_enabling_keyword_commands(self):
        event = self.mentioned("在线和战力查询怎么做", [{"type":"at", "data":{"qq":"10"}}])
        self.assertTrue(await EVENT_RULES.judge_direct_ai_request(event))
        self.assertTrue(await EVENT_RULES.judge_bot_addressed(event))
        self.assertFalse(await EVENT_RULES.judge_to_me(event))
        self.assertFalse(await EVENT_RULES.judge_honor_power_query(event))
        self.assertFalse(await EVENT_RULES.judge_super_command(event))

    async def test_hash_commands_keep_their_existing_route(self):
        event = self.mentioned("#在线", [SimpleNamespace(type="at", data={"qq":10})])
        self.assertTrue(await EVENT_RULES.judge_to_me(event))
        self.assertFalse(await EVENT_RULES.judge_direct_ai_request(event))

    async def test_commands_and_direct_mentions_only_deny_explicitly_disabled_qids(self):
        events = [EventStub("#在线"), EventStub("＃在线"),
                  self.mentioned("hello", [{"type":"at", "data":{"qq":"10"}}])]
        for event in events:
            for registered in (False, True):
                for enabled in (False, True):
                    with self.subTest(text=event.text, registered=registered, enabled=enabled), \
                         patch.object(EVENT_RULES, "qid", {"player": "10001"} if registered else {}), \
                         patch.object(ZFUNC, "get_battle_invisible_disabled_qids",
                                      return_value=[] if enabled else ["10001"]):
                        self.assertEqual(await EVENT_RULES.judge_qid_blocked(event), not enabled)

    async def test_ordinary_messages_do_not_check_disabled_qids(self):
        event = EventStub("普通聊天")
        with patch.object(ZFUNC, "get_battle_invisible_disabled_qids") as disabled_qids:
            self.assertFalse(await EVENT_RULES.judge_qid_blocked(event))
        disabled_qids.assert_not_called()

    async def test_other_mentions_quoted_mentions_and_inferred_to_me_do_not_trigger_ai(self):
        for segments in ([{"type":"at", "data":{"qq":"all"}}],
                         [{"type":"at", "data":{"qq":"20"}}],
                         [{"type":"reply", "data":{"id":"42"}}], []):
            event = self.mentioned("普通消息", segments, to_me=True)
            event.reply = SimpleNamespace(message=[SimpleNamespace(type="at", data={"qq":"10"})])
            self.assertFalse(await EVENT_RULES.judge_direct_ai_request(event))

    async def test_adapter_stripped_mention_remains_in_original_message(self):
        from nonebot.adapters.onebot.v11 import GroupMessageEvent
        from nonebot.adapters.onebot.v11.bot import _check_at_me
        event = GroupMessageEvent.model_validate({"time":0,"self_id":10,"post_type":"message",
            "message_type":"group","sub_type":"normal","message_id":42,"group_id":200,
            "user_id":1,"anonymous":None,"font":0,"sender":{"user_id":1,"nickname":"user"},
            "raw_message":"[CQ:at,qq=10] 在线", "message":[{"type":"at","data":{"qq":"10"}},
            {"type":"text","data":{"text":" 在线"}}]})
        _check_at_me(None, event)
        self.assertFalse(any(segment.type == "at" for segment in event.message))
        self.assertTrue(await EVENT_RULES.judge_direct_ai_request(event))

    async def test_bili_latest_does_not_fall_into_subscribe(self):
        event = EventStub("#订阅最新视频")
        self.assertTrue(await EVENT_RULES.judge_bili_video_latest(event))
        self.assertFalse(await EVENT_RULES.judge_bili_video_subscribe(event))

    async def test_bili_free_form_subscription_is_supported(self):
        event = EventStub("#订阅某个UP主")
        self.assertTrue(await EVENT_RULES.judge_bili_video_subscribe(event))
        self.assertFalse(await EVENT_RULES.judge_bili_video_latest(event))

    async def test_bili_unsubscribe_prefix_is_supported(self):
        self.assertTrue(
            await EVENT_RULES.judge_bili_video_unsubscribe(
                EventStub("#取消订阅某个UP主")
            )
        )

    async def test_ingress_records_reply_metadata_once(self):
        event = EventStub("普通聊天")
        event.group_id = 20001
        event.message_id = 30001
        event.original_message = [SimpleNamespace(type="reply", data={"id": "29999"})]
        captured = []
        original_record = ZFUNC.record_group_chat_message
        ZFUNC.record_group_chat_message = lambda *args, **kwargs: captured.append(
            ("history", args, kwargs)
        )
        try:
            with patch.object(ZFUNC, "automation_publish_event", return_value=[]):
                await EVENT_INGRESS.capture_group_message(event)
        finally:
            ZFUNC.record_group_chat_message = original_record

        self.assertEqual(captured[0][0], "history")
        self.assertEqual(captured[0][1], (20001, "10001", "普通聊天"))
        self.assertEqual(captured[0][2]["message_id"], 30001)
        self.assertEqual(captured[0][2]["reply_to_message_id"], "29999")


if __name__ == "__main__":
    unittest.main()

"""Canonical facts, bounded presentation context and graceful degradation."""

import asyncio
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch
import httpx
from glorybond.agent.provider import DeepSeekModel

from agent_runtime import FinalizationContext, Principal, RunRequest
from glorybond.agent.replies import ReplyComposer, ReplyPolicy, DeliveryHistory, expression_role, source_packet, validate_chat
from tests.test_agent_runtime import ScriptedModel


ROLE = json.loads(Path("resources/agent/roles/makise_kurisu.json").read_text())
DETAIL = "这8场拿下5胜，胜率62.5%，这段战绩整体表现不错。统计范围为这8场。" + "这些记录只描述当前样本，比较实力仍需要相同口径和充分依据。" * 12
CHAT = "这8场拿下5胜，胜率62.5%，这段表现不错。"


def context():
    request = RunRequest(
        "这8场5胜说明我强吗？",
        "session",
        Principal(
            "owner", frozenset({"roleplay.use"}), {"identity": {"name": "示例玩家65"}}
        ),
    )
    messages = [
        {"role": "system", "content": "policy"},
        {"role": "user", "content": request.user_message},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c", "function": {"name": "custom_query"}}],
        },
        {
            "role": "tool",
            "tool_call_id": "c",
            "content": json.dumps(
                {"ok": True, "games": 8, "wins": 5, "win_rate": 0.625}
            ),
        },
        {"role": "assistant", "content": DETAIL},
    ]
    return FinalizationContext(request, DETAIL, messages)


class Roles:
    def __init__(self, selected=None, length="concise"):
        self.selected = selected or ROLE
        self.length = length
        self.users = []

    async def manage(self, principal):
        self.users.append(principal.user_id)
        return {
            "selected": copy.deepcopy(self.selected),
            "preferences": {"length": self.length, "address": "", "style": "少用表情"},
            "memories": ["喜欢玩安琪拉"],
        }


def response(chat=CHAT):
    return {
        "role": "assistant",
        "content": json.dumps({"chat": chat}, ensure_ascii=False),
    }


class ValidationTests(unittest.TestCase):
    def test_detail_edit_preserves_all_numeric_literals_and_source_links(self):
        evidence = DETAIL + " https://example.com/source"
        for detailed in ("只留下结论。", DETAIL, evidence + " 新增99场。",
                         evidence + " https://new.example/source"):
            with self.subTest(detailed=detailed), self.assertRaises(ValueError):
                validate_chat(json.dumps({"chat": CHAT, "detailed": detailed}), evidence, ReplyPolicy())
        edited = "统计范围为这8场，5胜，胜率62.5%。 https://example.com/source"
        with self.assertRaises(ValueError):
            validate_chat(json.dumps({"chat": CHAT, "detailed": edited}), evidence, ReplyPolicy())
        self.assertEqual(validate_chat(json.dumps({"chat": CHAT, "detailed": evidence}), evidence, ReplyPolicy()), CHAT)

    def test_detail_edit_cannot_be_blank_or_exceed_the_source_budget(self):
        for detailed in (" ", "长" * 1001):
            with self.subTest(detailed=detailed[:10]), self.assertRaises(ValueError):
                validate_chat(json.dumps({"chat": "接着聊。", "detailed": detailed}),
                              "原始回答。", ReplyPolicy(source_max_chars=1000))

    def test_reasoning_and_quotations_are_not_rejected_by_word_bans(self):
        for chat in ("只能参考这些数据。", "不是实力提升，而是队友配合。", "这不能表明实力。",
                     "没有详细的证据。", "先说清楚，统计覆盖这8场。"):
            with self.subTest(chat=chat):
                self.assertEqual(validate_chat(response(chat=chat)["content"], DETAIL, ReplyPolicy()), chat)
        quoted = '原话是“只能参考这些数据”。统计覆盖这8场。'
        self.assertEqual(validate_chat(response(chat=quoted)["content"], DETAIL, ReplyPolicy()), quoted)

    def test_unknown_delivery_variant_cannot_select_an_arbitrary_output(self):
        with self.assertRaises(ValueError):
            validate_chat(json.dumps({'chat': CHAT, 'default_variant': 'private'}), DETAIL, ReplyPolicy())

    def test_numbers_percentage_conversion_and_links_are_preserved(self):
        policy = ReplyPolicy()
        chat = validate_chat(response()["content"], DETAIL, policy)
        self.assertEqual(chat, CHAT)
        for bad in [
            response(chat="8场6胜，75%。"),
            response(chat="**62.5%**"),
            response(chat="x" * 281),
            response(chat="数据见 https://unknown.example/data"),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_chat(bad["content"], DETAIL, policy)
        chat = validate_chat(
            response(chat="win rate 62.5%")["content"],
            "win_rate=0.625",
            policy,
        )
        self.assertIn("62.5%", chat)
        validate_chat(
            response(chat=CHAT + "\nhttps://example.com/data")["content"],
            DETAIL + " https://example.com/data",
            policy,
        )

    def test_empty_chat_and_unsupported_extra_fields_are_rejected(self):
        for value in [
            {},
            {"detailed": "x", "chat": " "},
            {"detailed": "x", "chat": "y", "user_id": "other"},
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_chat(json.dumps(value), DETAIL, ReplyPolicy())

    def test_presentation_uses_one_answer_even_with_conflicting_raw_sources(self):
        ctx = context()
        ctx.messages.insert(1, {"role": "assistant", "content": "旧结论：8负5胜"})
        ctx.messages[-2]["content"] = json.dumps(
            {"unrelated_chat": "他在17场里输9场", "example": "5胜8负"}
        )
        original = copy.deepcopy(ctx.messages)
        packet = source_packet(ctx)
        self.assertEqual(packet, {"question": ctx.request.user_message, "answer": DETAIL})
        self.assertNotIn("5胜8负", json.dumps(packet, ensure_ascii=False))
        self.assertNotIn("17场", json.dumps(packet, ensure_ascii=False))
        self.assertEqual(ctx.messages, original)

    def test_role_voice_excludes_biography_and_old_profiles_keep_expression(self):
        packet = expression_role(ROLE)
        self.assertEqual(packet["voice"], ROLE["voice"])
        self.assertNotIn("profile", packet)
        legacy = expression_role(
            {"name": "角色", "profile": json.dumps({
                "background": "很长的剧情", "personality": "温和", "speech_style": "短句"
            })}
        )
        self.assertEqual(legacy["expression"], {"personality": "温和", "speech_style": "短句"})


class ComposerTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_short_answer_keeps_meaning_and_skips_a_second_model(self):
        draft = "像是甲发的，但图里的人还不能确认。"
        ctx = FinalizationContext(RunRequest("你怎么看", "session",
                                  Principal("owner", frozenset({"roleplay.use"}))), draft, [])
        model = ScriptedModel([])
        answer = await ReplyComposer(model=model, roles=Roles()).finalize(ctx, AsyncMock())
        self.assertEqual(answer.variants, {"detailed": draft, "chat": draft})
        self.assertEqual(answer.history_text, draft)
        self.assertEqual(model.requests, [])

    async def test_empty_reply_repair_drops_whitespace_and_keeps_the_comparison(self):
        brief = "你的占比低于整体，但缺少同级随机分组的对照，判断不了哪种分组更均衡。"
        draft = brief + "\n\n" + "整体统计来自已完成的对局。" * 10
        ctx = FinalizationContext(RunRequest("比同级随机分组更均衡吗？", "session",
                                  Principal("owner", frozenset({"roleplay.use"}))), draft, [])
        model = ScriptedModel([{"role": "assistant", "content": " " * 95}, response(brief)])
        answer = await ReplyComposer(model=model, roles=Roles()).finalize(ctx, AsyncMock())
        self.assertEqual(answer.variants, {"chat": brief, "detailed": draft})
        self.assertEqual(answer.history_text, draft)
        self.assertEqual(model.schemas, [[], []])
        repair = model.requests[1]
        self.assertFalse(any(not msg["content"].strip() for msg in repair))
        self.assertIn("50字", repair[-1]["content"])
        self.assertIn("比较对象", repair[0]["content"])

    async def test_failed_repair_keeps_the_complete_opening_and_full_history(self):
        opening = "第二周打得最吃力，20场只赢6场。这是这次的低谷，还看不出每个赛季都会如此。"
        draft = opening + "\r\n\r\n" + DETAIL
        ctx = FinalizationContext(context().request, draft, [])
        model = ScriptedModel([response("长" * 108), response("新增了999局。")])
        answer = await ReplyComposer(model=model, roles=Roles()).finalize(ctx, AsyncMock())
        self.assertTrue(answer.metadata["degraded"])
        self.assertEqual(answer.text, opening + "（原文节选）")
        self.assertEqual(answer.variants, {"chat": answer.text, "detailed": draft})
        self.assertEqual(answer.history_text, draft)
        self.assertEqual(len(model.requests), 2)
        self.assertIn("108字，最多100字", model.requests[1][-1]["content"])

    async def test_degraded_reply_never_slices_a_long_or_incomplete_opening(self):
        for first in ("长" * 101 + "。", "情况如下：", "**下面是结论。**", "## 结论。"):
            with self.subTest(first=first[:8]):
                draft = first + "\n\n" + DETAIL
                ctx = FinalizationContext(context().request, draft, [])
                composer = ReplyComposer(model=ScriptedModel([response("999局。")]),
                                         roles=Roles(), policy=ReplyPolicy(max_attempts=1))
                answer = await composer.finalize(ctx, AsyncMock())
                self.assertEqual(answer.variants, {"chat": draft, "detailed": draft})
                self.assertEqual(answer.history_text, draft)

    async def test_invalid_detail_edit_uses_the_existing_repair_budget(self):
        invalid = {"role": "assistant", "content": json.dumps({"chat": CHAT, "detailed": "结论不错。"})}
        model = ScriptedModel([invalid, response()])
        answer = await ReplyComposer(model=model, roles=Roles()).finalize(context(), AsyncMock())
        self.assertEqual(answer.variants["detailed"], DETAIL)
        self.assertEqual(answer.history_text, DETAIL)
        self.assertEqual(len(model.requests), 2)

    async def test_expression_repairs_new_facts_with_existing_budget_and_keeps_detail(self):
        model = ScriptedModel([response(chat="这100场全赢。"), response()])
        emitted = []
        async def emit(kind, data, **kwargs):
            emitted.append(kind)
        answer = await ReplyComposer(model=model, roles=Roles()).finalize(context(), emit)
        self.assertEqual(answer.text, CHAT)
        self.assertEqual(answer.variants["detailed"], DETAIL)
        self.assertEqual(len(model.requests), 2)
        self.assertIn("reply.validation", emitted)
        self.assertLess(len(model.requests[0][0]["content"]), 1000)

    async def test_qq_degraded_full_draft_retains_detailed_delivery(self):
        model = ScriptedModel([{"role": "assistant", "content": "invalid"}])
        answer = await ReplyComposer(model=model, roles=Roles(),
            policy=ReplyPolicy(select_delivery_variant=True, max_attempts=1)).finalize(context(), AsyncMock())
        self.assertEqual(answer.text, DETAIL)
        self.assertEqual(answer.metadata["default_variant"], "detailed")

    async def test_qq_variant_selection_requires_a_valid_explicit_choice(self):
        invalid = response()
        valid = response()
        value = json.loads(valid['content'])
        value['default_variant'] = 'detailed'
        valid['content'] = json.dumps(value, ensure_ascii=False)
        model = ScriptedModel([invalid, valid])
        events = []
        async def emit(kind, data, **kwargs):
            events.append(kind)
        answer = await ReplyComposer(model=model, roles=Roles(),
                                     policy=ReplyPolicy(select_delivery_variant=True)).finalize(context(), emit)
        self.assertEqual(answer.text, DETAIL)
        self.assertEqual(answer.variants['chat'], CHAT)
        self.assertEqual(answer.metadata['default_variant'], 'detailed')
        self.assertIn('reply.validation', events)
        self.assertEqual(len(model.requests), 2)

    async def test_json_mode_wire_request_is_tool_free_and_preserves_usage(self):
        observed = []

        def transport(request):
            observed.append(json.loads(request.content))
            frame = {
                "choices": [
                    {
                        "delta": {"content": response()["content"]},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 200,
                    "completion_tokens": 40,
                    "total_tokens": 240,
                },
            }
            return httpx.Response(
                200, text="data: " + json.dumps(frame) + "\n\ndata: [DONE]\n\n"
            )

        client_type = httpx.AsyncClient
        model = DeepSeekModel(
            api_key="test-key",
            base_url="https://api.deepseek.com",
            model="text-model",
            thinking=False,
            response_format={"type": "json_object"},
        )
        with patch(
            "glorybond.agent.provider.httpx.AsyncClient",
            side_effect=lambda **kw: client_type(
                transport=httpx.MockTransport(transport), **kw
            ),
        ):
            result = await model.complete(
                [{"role": "user", "content": "JSON response"}], [], AsyncMock()
            )
        self.assertEqual(observed[0]["response_format"], {"type": "json_object"})
        self.assertEqual(observed[0]["thinking"], {"type": "disabled"})
        self.assertNotIn("tools", observed[0])
        self.assertEqual(result["usage"]["total_tokens"], 240)

    async def test_group_text_is_default_detail_is_immutable_and_history_not_doubled(self):
        roles = Roles()
        model = ScriptedModel([response()])
        events = []

        async def emit(kind, data, **kw):
            events.append((kind, data, kw))

        answer = await ReplyComposer(model=model, roles=roles).finalize(context(), emit)
        self.assertEqual(answer.text, CHAT)
        self.assertEqual(answer.variants, {"detailed": DETAIL, "chat": CHAT})
        self.assertEqual(DETAIL, answer.history_text)
        self.assertEqual(roles.users, ["owner"])
        self.assertEqual(answer.metadata["role_id"], "makise_kurisu")
        packet = json.loads(model.requests[0][1]["content"])
        self.assertEqual(packet["role"], {"name": ROLE["name"]})
        self.assertNotIn("profile", packet["role"])
        self.assertEqual(packet["answer"], DETAIL)
        self.assertEqual(set(packet), {"question", "answer", "role", "preferences"})
        self.assertNotIn("喜欢玩安琪拉", json.dumps(packet, ensure_ascii=False))
        self.assertEqual(packet["preferences"]["style"], "少用表情")
        self.assertEqual(model.schemas, [[]])
        self.assertEqual(
            [e[0] for e in events], ["reply.model.request", "reply.model.response"]
        )

    async def test_latest_role_is_used_even_when_original_task_prompt_has_old_role(
        self,
    ):
        neutral = json.loads(Path("resources/agent/roles/assistant.json").read_text())
        model = ScriptedModel(
            [response(chat="8场5胜，胜率62.5%。样本较少，暂时不足以判断实力。")]
        )

        async def emit(*args, **kw):
            pass

        answer = await ReplyComposer(
            model=model,
            roles=Roles(neutral),
            policy=ReplyPolicy(history_variant="chat"),
        ).finalize(context(), emit)
        self.assertEqual(answer.metadata["role_id"], "assistant")
        self.assertEqual(answer.history_text, answer.text)
        self.assertEqual(
            json.loads(model.requests[0][1]["content"])["role"]["name"],
            neutral["name"],
        )

    async def test_literal_guard_repair_does_not_repeat_tools_or_mutate_detail(self):
        model = ScriptedModel([response(chat="8场6胜，75%。"), response()])
        events = []

        async def emit(kind, data, **kw):
            events.append(kind)

        answer = await ReplyComposer(model=model, roles=Roles()).finalize(
            context(), emit
        )
        self.assertEqual(answer.text, CHAT)
        self.assertEqual(answer.variants["detailed"], DETAIL)
        self.assertEqual(len(model.requests), 2)
        self.assertEqual(model.schemas, [[], []])
        self.assertIn("reply.validation", events)
        self.assertNotIn("tool.call", events)

    async def test_repair_exhaustion_keeps_original_detail_and_reports_degradation(
        self,
    ):
        model = ScriptedModel(
            [
                {"role": "assistant", "content": "invalid json"},
                response(chat="new number 999"),
            ]
        )
        events = []

        async def emit(kind, data, **kw):
            events.append(kind)

        answer = await ReplyComposer(model=model, roles=Roles()).finalize(
            context(), emit
        )
        self.assertTrue(answer.metadata["degraded"])
        self.assertEqual(answer.variants["detailed"], DETAIL)
        self.assertEqual(answer.history_text, DETAIL)
        self.assertEqual(len(model.requests), 2)
        self.assertIn("reply.failure", events)
        self.assertIn("run.warning", events)

    async def test_large_source_keeps_original_without_truncation_or_model_call(self):
        ctx = context()
        draft = DETAIL * 100
        ctx = FinalizationContext(ctx.request, draft, ctx.messages)
        model = ScriptedModel([])

        async def emit(*args, **kw):
            pass

        answer = await ReplyComposer(
            model=model, roles=Roles(), policy=ReplyPolicy(source_max_chars=1000)
        ).finalize(ctx, emit)
        self.assertTrue(answer.metadata["degraded"])
        self.assertEqual(answer.history_text, draft)
        self.assertEqual(model.requests, [])

    async def test_concise_preference_changes_generation_budget_before_request(self):
        long_chat = "自然中文" * 40

        async def emit(*args, **kw):
            pass

        concise_model = ScriptedModel([response(chat=long_chat), response()])
        answer = await ReplyComposer(model=concise_model, roles=Roles()).finalize(context(), emit)
        self.assertIn("最多100字", concise_model.requests[0][0]["content"])
        self.assertEqual(len(concise_model.requests), 2)
        self.assertEqual(answer.text, CHAT)
        standard_model = ScriptedModel([response(chat=long_chat)])
        answer = await ReplyComposer(model=standard_model, roles=Roles(length="standard")).finalize(context(), emit)
        self.assertIn("最多280字", standard_model.requests[0][0]["content"])
        self.assertEqual(len(standard_model.requests), 1)
        self.assertEqual(answer.text, long_chat)

    async def test_no_role_permission_never_reads_user_role_or_memory(self):
        ctx = context()
        principal = Principal("old-task", frozenset())
        ctx = FinalizationContext(RunRequest("问题", "session", principal), DETAIL, ctx.messages)
        roles = Roles()
        model = ScriptedModel([response()])

        async def emit(*args, **kw):
            pass

        await ReplyComposer(model=model, roles=roles).finalize(ctx, emit)
        self.assertEqual(roles.users, [])
        packet = json.loads(model.requests[0][1]["content"])
        self.assertEqual(packet["role"]["name"], "通用助手")

    async def test_phase_timeout_degrades_and_user_cancellation_propagates(self):
        started = asyncio.Event()

        class Pending:
            async def complete(self, *args):
                started.set()
                await asyncio.Event().wait()

        async def emit(*args, **kw):
            pass

        answer = await ReplyComposer(
            model=Pending(), roles=Roles(), policy=ReplyPolicy(timeout_seconds=0.01)
        ).finalize(context(), emit)
        self.assertTrue(answer.metadata["degraded"])
        started.clear()
        task = asyncio.create_task(
            ReplyComposer(model=Pending(), roles=Roles()).finalize(context(), emit)
        )
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task


class StagedDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_web_delivery_history_keeps_parts_out_of_expression_input_and_variants(self):
        from types import SimpleNamespace
        from glorybond.apps.console.server import EventBroker
        ctx = context()
        broker = EventBroker(SimpleNamespace(redact=lambda value: value))
        part = '第一部分：统计的适用范围有限。'
        await broker.publish({'run_id': ctx.request.run_id, 'session_id': 'session',
                              'kind': 'output.message', 'data': {'kind': 'partial', 'text': part}})
        model = ScriptedModel([response()])
        composer = ReplyComposer(model=model, roles=Roles(), delivery_history=broker.delivery_history)
        answer = await composer.finalize(ctx, AsyncMock())
        self.assertEqual(answer.history_text, part + '\n\n' + DETAIL)
        self.assertEqual(answer.variants['detailed'], DETAIL)
        self.assertEqual(answer.text, CHAT)
        self.assertNotIn(part, json.dumps(model.requests, ensure_ascii=False))
        await broker.publish({'run_id': ctx.request.run_id, 'session_id': 'session',
                              'kind': 'run.end', 'data': {'status': 'completed'}})
        self.assertEqual(broker.delivery_history.parts, {})

    async def test_concurrent_run_isolation_and_failure_fallback_preserve_only_answer_parts(self):
        ctx = context()
        history = DeliveryHistory()
        for run, kind, text in ((ctx.request.run_id, 'partial', '已发送的依据。'),
                                 ('other', 'partial', '别人的回答'),
                                 (ctx.request.run_id, 'progress', '正在生成'),
                                 (ctx.request.run_id, 'notification', '定时提醒')):
            history.record({'run_id': run, 'kind': 'output.message', 'data': {'kind': kind, 'text': text}})
        composer = ReplyComposer(model=ScriptedModel([{'role': 'assistant', 'content': 'invalid'}]),
                                 roles=Roles(), policy=ReplyPolicy(max_attempts=1), delivery_history=history)
        answer = await composer.finalize(ctx, AsyncMock())
        self.assertTrue(answer.metadata['degraded'])
        self.assertEqual(answer.history_text, '已发送的依据。\n\n' + DETAIL)


if __name__ == "__main__":
    unittest.main()

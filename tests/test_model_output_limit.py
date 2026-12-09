"""Provider truncation must not become a partial answer or executed action."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from agent_runtime import AgentRuntime, Principal, RunRequest, ToolRegistry

from glorybond.agent.provider import DeepSeekModel, ModelOutputLimit
from tests import test_agent_runtime as fixtures


class ModelOutputLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_truncated_reasoning_text_and_complete_tool_json_all_fail_without_fallback(self):
        call = {"index": 0, "id": "action", "type": "function",
                "function": {"name": "write_action", "arguments": "{}"}}
        for delta in ({"reasoning_content": "unfinished reasoning"}, {"content": "partial answer"},
                      {"tool_calls": [call]}):
            with self.subTest(delta=list(delta)):
                requests = []
                usage = {"prompt_tokens": 200, "completion_tokens": 4096}
                def respond(request):
                    requests.append(request)
                    frame = {"choices": [{"delta": delta, "finish_reason": "length"}], "usage": usage}
                    return httpx.Response(200, text="data: " + json.dumps(frame) + "\n\ndata: [DONE]\n\n")
                model = DeepSeekModel(api_key="secret", base_url="https://primary.invalid", model="test",
                    fallback={"api_key": "secret", "base_url": "https://backup.invalid", "model": "backup"})
                client = httpx.AsyncClient
                with patch("glorybond.agent.provider.httpx.AsyncClient", side_effect=lambda **kw:
                           client(transport=httpx.MockTransport(respond), **kw)):
                    with self.assertRaises(ModelOutputLimit) as error:
                        await model.complete([], [], AsyncMock())
                self.assertEqual(error.exception.usage, usage)
                self.assertIn("4096", str(error.exception))
                self.assertEqual(len(requests), 1)

    async def test_runtime_does_not_execute_valid_call_in_truncated_batch_or_save_partial_answer(self):
        call = {"index": 0, "id": "action", "type": "function",
                "function": {"name": "write_action", "arguments": "{}"}}
        frame = {"choices": [{"delta": {"content": "partial", "tool_calls": [call]}, "finish_reason": "length"}]}
        model = DeepSeekModel(api_key="secret", base_url="https://primary.invalid", model="test")
        state, sink = fixtures.State(), fixtures.Sink()
        runtime = AgentRuntime(model=model, registry=ToolRegistry(), state=state, output=sink, clock=fixtures.Clock())
        client = httpx.AsyncClient
        with patch("glorybond.agent.provider.httpx.AsyncClient", side_effect=lambda **kw: client(
                transport=httpx.MockTransport(lambda req: httpx.Response(200, text="data: " + json.dumps(frame) + "\n\n")), **kw)):
            result = await runtime.run(RunRequest("do a task", "s", Principal("u")))
        self.assertIn("长度限制", result["error"])
        self.assertFalse(any(event["kind"] in {"tool.call", "output.message"} for event in sink.events))
        self.assertFalse(await state.load_dialogue("s"))

    async def test_deepseek_effort_reaches_provider_only_for_supported_thinking_requests(self):
        for model_name, protocol, thinking, choice, expected in (
            ("deepseek-flash", "deepseek", True, "auto", "low"),
            ("deepseek/deepseek-flash", "deepseek", True, "auto", "low"),
            ("deepseek-flash", "deepseek", True, "required", None),
            ("deepseek-flash", "deepseek", False, "auto", None),
            ("other-model", "deepseek", True, "auto", None),
            ("doubao-vision", "ark", True, "auto", None)):
            with self.subTest(model=model_name, protocol=protocol, thinking=thinking, choice=choice):
                bodies = []
                def respond(request):
                    bodies.append(json.loads(request.content))
                    return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n')
                model = DeepSeekModel(api_key="secret", base_url="https://test.invalid", model=model_name,
                                      protocol=protocol, thinking=thinking, reasoning_effort="low")
                client = httpx.AsyncClient
                with patch("glorybond.agent.provider.httpx.AsyncClient", side_effect=lambda **kw:
                           client(transport=httpx.MockTransport(respond), **kw)):
                    await model.complete([], [{"type": "function", "function": {"name": "read"}}], AsyncMock(), tool_choice=choice)
                self.assertEqual(bodies[0].get("reasoning_effort"), expected)

    async def test_aborted_stream_cannot_be_accepted_as_complete(self):
        client = httpx.AsyncClient
        for finish in ("aborted", "insufficient_system_resource", "content_filter"):
            frame = {"choices": [{"delta": {"content": "partial"}, "finish_reason": finish}]}
            model = DeepSeekModel(api_key="secret", base_url="https://test.invalid", model="test")
            with patch("glorybond.agent.provider.httpx.AsyncClient", side_effect=lambda **kw: client(
                    transport=httpx.MockTransport(lambda req: httpx.Response(200, text="data: " + json.dumps(frame) + "\n\n")), **kw)):
                with self.assertRaisesRegex(RuntimeError, finish):
                    await model.complete([], [], AsyncMock())

import asyncio
import json
import traceback
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from tools.debugger import import_project_module
from glorybond.apps.qq import errors

with patch("nonebot.get_driver", return_value=SimpleNamespace(on_startup=lambda fn: fn)):
    sender = import_project_module("glorybond.apps.qq.message_sender")


class ErrorReportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        errors._recent.clear()
        self.queue = Mock()
        self.patchers = [patch.object(sender.dmc, "MessageQueue", self.queue),
                         patch.object(errors.logging, "getLogger", return_value=Mock())]
        for p in self.patchers:
            p.start()
            self.addCleanup(p.stop)

    def payloads(self):
        return [json.loads(c.args[1]) for c in self.queue.lpush.call_args_list]

    def test_group_reports_are_literal_forwards_without_admin_copy(self):
        event = SimpleNamespace(group_id=123, message_id=456)
        self.assertTrue(errors.report_exception(ValueError("invalid [CQ:at,qq=all]"), operation="查询", event=event))
        group, = self.payloads()
        self.assertEqual((group["kind"], group["toid"]), ("group_forward", 123))
        self.assertEqual(group["automation_metadata"]["source"], "diagnostic")
        for node in group["messages"]:
            self.assertEqual(node["data"]["content"][0]["type"], "text")
        self.assertIn("精简 traceback", group["messages"][1]["data"]["content"][0]["data"]["text"])
        self.assertIn("invalid [CQ:at,qq=all]", group["messages"][1]["data"]["content"][0]["data"]["text"])

    def test_private_input_does_not_get_routed_to_default_group(self):
        event = SimpleNamespace(message_id=456, get_user_id=lambda: "321")
        errors.report_exception(RuntimeError("failure"), operation="私聊处理", event=event)
        self.assertEqual(len(self.payloads()), 1)
        self.assertTrue(all(p["type"] == "private" for p in self.payloads()))
        self.assertEqual(self.payloads()[0]["toid"], 321)
        self.assertNotIn("精简 traceback", json.dumps(self.payloads(), ensure_ascii=False))

    def test_background_failure_uses_configured_group_and_is_throttled(self):
        self.assertTrue(errors.report_exception(TimeoutError(), operation="定时任务"))
        self.assertFalse(errors.report_exception(TimeoutError(), operation="定时任务"))
        self.assertEqual(len(self.payloads()), 1)
        group = self.payloads()[0]
        self.assertEqual(str(group["toid"]), str(sender.confs["QQBot"]["group_qid"]))
        self.assertIn("超时", group["messages"][0]["data"]["content"][0]["data"]["text"])

    def test_different_foreground_requests_are_not_throttled_together(self):
        for message_id in (1, 2):
            errors.report_exception(ValueError("bad"), operation="查询", event=SimpleNamespace(group_id=123, message_id=message_id))
        self.assertEqual(len(self.payloads()), 2)

    def test_queue_failure_does_not_escape_or_recurse(self):
        self.queue.lpush.side_effect = ConnectionError("queue offline")
        self.assertFalse(errors.report_exception(RuntimeError("original"), operation="查询"))
        self.assertEqual(self.queue.lpush.call_count, 1)

    def test_cancellation_does_not_send_anything(self):
        self.assertFalse(errors.report_exception(asyncio.CancelledError(), operation="对话"))
        self.queue.lpush.assert_not_called()

    def test_chained_exception_preserves_original_traceback_and_readable_reason(self):
        try:
            try:
                raise TimeoutError()
            except TimeoutError as exc:
                raise RuntimeError("upload https://host/private?signature=secret /srv/private/file token=abc MySecret") from exc
        except RuntimeError as exc:
            nodes = errors.build_report(exc, operation="处理", report_id="test")
            self.assertEqual(nodes[1], "".join(traceback.format_exception(exc)))
            report = "\n".join(nodes)
        for private in ("https://host", "/srv/private", "signature", "abc", "MySecret"):
            self.assertIn(private, report)
        self.assertIn("超时", report)
        self.assertIn("TimeoutError", report)
        self.assertIn("test_qq_errors.py", report)
        self.assertIn("Traceback (most recent call last)", report)
        self.assertNotIn("错误原因（已脱敏）", report)
        self.assertNotIn("诊断位置", report)

    def test_http_error_preserves_full_message_without_truncation(self):
        message = 'service returned personal document contents ' + 'x' * 1000
        error = RuntimeError(message)
        error.response = SimpleNamespace(status_code=403)
        report = "\n".join(errors.build_report(error, operation="读取", report_id="test"))
        self.assertIn(message, report)
        self.assertIn("HTTP 403", report)

    def test_unknown_causes_are_omitted_and_known_failures_remain_literal(self):
        for error, fact in ((ConnectionError(), "连接失败"), (TimeoutError(), "操作超时")):
            report = errors.build_report(error, operation="查询", report_id="test")[0]
            self.assertIn(fact, report)
            for speculation in ("可能", "代理", "服务响应", "尚未确认"):
                self.assertNotIn(speculation, report)
        report = errors.build_report(RuntimeError(), operation="查询", report_id="test")[0]
        self.assertEqual(report.splitlines()[1][:3], "时间：")
        from glorybond.apps.qq.agent.trace import failure_summary
        summary = failure_summary({"events": [{"kind": "run.error", "data": {"type": "RuntimeError"}}]})
        self.assertIn("RuntimeError", summary)
        for omitted in ("错误信息：", "失败阶段：", "未记录", "未知", "可能"):
            self.assertNotIn(omitted, summary)

    def test_group_traceback_keeps_chain_and_last_frames_but_log_is_complete(self):
        namespace = {}
        filename = str(errors._PROJECT_ROOT / 'src/glorybond/failure_fixture.py')
        source = '\n'.join(f'def frame_{i}():\n    frame_{i+1}()' for i in range(7))
        source += '\ndef frame_7():\n    raise TimeoutError("upstream timed out")'
        exec(compile(source, filename, 'exec'), namespace)
        try:
            try:
                namespace['frame_0']()
            except TimeoutError as cause:
                raise RuntimeError('operation incomplete') from cause
        except RuntimeError as error:
            self.assertTrue(errors.report_exception(error, operation="查询", event=SimpleNamespace(group_id=123, message_id=456)))
            group, = self.payloads()
            text = group['messages'][1]['data']['content'][0]['data']['text']
            self.assertIn('TimeoutError: upstream timed out', text)
            self.assertIn('RuntimeError: operation incomplete', text)
            self.assertIn('direct cause', text)
            self.assertIn('in frame_3', text)
            self.assertIn('in frame_7', text)
            self.assertNotIn('in frame_0', text)
            self.assertIn('src/glorybond/failure_fixture.py', text)
            self.assertNotIn(str(errors._PROJECT_ROOT), text)
            self.assertNotIn("raise RuntimeError", text)
            logged = errors.logging.getLogger().error.call_args
            full = ''.join(traceback.format_exception(*logged.kwargs['exc_info']))
            self.assertEqual(full, ''.join(traceback.format_exception(error)))
            self.assertIn('in frame_0', full)
            self.assertIn(filename, full)
            self.assertIn(group['automation_metadata']['error_report_id'], logged.args[1])

    def test_compact_traceback_preserves_implicit_context_and_exception_groups(self):
        try:
            try:
                raise ValueError('original input')
            except ValueError:
                raise ExceptionGroup('parallel failures', [TimeoutError('deadline'), RuntimeError('downstream')])
        except ExceptionGroup as error:
            text = errors.compact_traceback(error)
        for expected in ('ValueError: original input', 'During handling', 'parallel failures',
                         'TimeoutError: deadline', 'RuntimeError: downstream'):
            self.assertIn(expected, text)
        self.assertNotIn('raise ', text)

    def test_duplicate_exception_is_not_sent_twice(self):
        error = RuntimeError('failure')
        event = SimpleNamespace(group_id=123, message_id=456)
        self.assertTrue(errors.report_exception(error, operation='查询', event=event))
        self.assertFalse(errors.report_exception(error, operation='兜底', event=event))
        self.assertEqual(len(self.payloads()), 1)

    async def test_diagnostic_delivery_failure_does_not_generate_another_report(self):
        payload = {"type": "group", "toid": 123, "kind": "group_forward", "messages": [],
                   "automation_metadata": {"source": "diagnostic"}}
        bot = SimpleNamespace(send_group_forward_msg=AsyncMock(side_effect=RuntimeError("fail")))
        with patch.object(sender, "log_message"):
            await sender._handle_forward_msg(bot, payload)
        self.queue.lpush.assert_not_called()

    async def test_diagnostics_do_not_trigger_automation(self):
        facade = import_project_module("glorybond.features.facade")
        payload = {"type": "group", "toid": 123, "content": "diagnostic",
                   "automation_metadata": {"source": "diagnostic"}}
        with patch.object(facade, "automation_publish_event") as publish:
            await sender._automation_before_send(payload)
            await sender._automation_sent(payload, {"message_id": 12})
        publish.assert_not_called()

    def test_legacy_partial_report_preserves_reason_without_parameters(self):
        errors.report_error_text("采集异常 count=1\n1. source name params={'private': 1} err=TimeoutError('deadline')", operation="采集", partial=True)
        rendered = json.dumps(self.payloads(), ensure_ascii=False)
        self.assertIn("deadline", rendered)
        self.assertNotIn("params", rendered)
        self.assertIn("已有结果", rendered)

    async def test_hooks_report_only_our_unhandled_failures(self):
        callbacks = []
        scheduler = Mock()
        scheduler.get_job.return_value = SimpleNamespace(func=SimpleNamespace(__module__="glorybond.apps.qq.scheduler"))
        with patch("nonebot.message.run_postprocessor", side_effect=lambda fn: callbacks.append(fn) or fn):
            errors.register_error_hooks(scheduler)
        error = RuntimeError("unhandled")
        event = SimpleNamespace(group_id=123, message_id=456)
        with patch.object(errors, "report_exception") as report:
            await callbacks[0](SimpleNamespace(module_name="glorybond.apps.qq.events"), event, error)
            report.assert_called_once_with(error, operation="消息处理", event=event)
            report.reset_mock()
            await callbacks[0](SimpleNamespace(module_name="external_plugin"), event, error)
            await callbacks[0](SimpleNamespace(module_name="glorybond.apps.qq.events"), event, None)
            report.assert_not_called()
            listener = scheduler.add_listener.call_args.args[0]
            listener(SimpleNamespace(exception=error, job_id="test_job"))
            report.assert_called_once_with(error, operation="后台任务 test_job")


if __name__ == "__main__":
    unittest.main()

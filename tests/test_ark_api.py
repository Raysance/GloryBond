import unittest
from unittest.mock import patch

import httpx

from tools.debugger import import_project_module


ZAPI = import_project_module("glorybond.integrations.api")
AI_ADAPTER = import_project_module("glorybond.integrations.ai")


class ArkApiTests(unittest.TestCase):
    def test_read_timeout_has_one_request_with_the_longer_wait_budget(self):
        requests = []
        def fail(request):
            requests.append(request)
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        original = AI_ADAPTER.OpenAI
        with httpx.Client(transport=httpx.MockTransport(fail), trust_env=False) as http_client, \
             patch.object(AI_ADAPTER, "chat_api_config", {}), \
             patch.object(AI_ADAPTER, "confs", {"QQBot": {"ark_key": "test-key", "ark_responses_model": "test-model"}}), \
             patch.object(AI_ADAPTER, "ark_model_url", "https://ark.invalid/v3"), \
             patch.object(AI_ADAPTER, "OpenAI", side_effect=lambda **kwargs: original(http_client=http_client, **kwargs)), \
             patch.object(AI_ADAPTER, "append_hok_exception_log") as logged:
            self.assertEqual(ZAPI.ark_api("synthetic request"), "")
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].extensions["timeout"]["read"], 120)
        logged.assert_called_once()

    def test_returns_empty_string_when_ark_request_fails(self):
        original_openai = AI_ADAPTER.OpenAI
        original_append_log = AI_ADAPTER.append_hok_exception_log
        original_qqbot = AI_ADAPTER.confs.get("QQBot")
        logged = []

        class FailingResponses:
            @staticmethod
            def create(**kwargs):
                raise RuntimeError("endpoint closed")

        class FailingOpenAI:
            def __init__(self, **kwargs):
                self.responses = FailingResponses()

        AI_ADAPTER.OpenAI = FailingOpenAI
        AI_ADAPTER.confs["QQBot"] = {"ark_key": "test-key", "ark_responses_model": "test-model"}
        AI_ADAPTER.append_hok_exception_log = lambda error, context=None: logged.append(
            (error, context)
        )
        try:
            result = ZAPI.ark_api("fetch news")
        finally:
            AI_ADAPTER.OpenAI = original_openai
            AI_ADAPTER.append_hok_exception_log = original_append_log
            if original_qqbot is None:
                AI_ADAPTER.confs.pop("QQBot", None)
            else:
                AI_ADAPTER.confs["QQBot"] = original_qqbot

        self.assertEqual(result, "")
        self.assertEqual(logged[0][1], {"function": "ark_api"})
        self.assertIn("endpoint closed", logged[0][0])


if __name__ == "__main__":
    unittest.main()

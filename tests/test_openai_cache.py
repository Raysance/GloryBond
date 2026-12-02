"""Responses cache prefixes survive runtime facts and authorized tool discovery."""
import asyncio
import copy
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from glorybond.agent.model_metadata import observe_model_event
from glorybond.agent.provider import DeepSeekModel, ModelUnavailable


def tool(name, description='Read a synthetic value'):
    return {'type': 'function', 'function': {'name': name, 'description': description,
            'parameters': {'type': 'object', 'properties': {}}}}


def event(kind, data=None, run='cache-test'):
    observe_model_event({'kind': kind, 'run_id': run, 'time': '2026-12-03T00:00:00+08:00',
                         'data': data or {}, 'metadata': {}})


def response(index):
    return httpx.Response(200, text='data: '+json.dumps({
        'type': 'response.completed', 'response': {'id': f'resp_{index}', 'status': 'completed',
            'model': 'gpt-6.2-sol', 'output': [{'type': 'message', 'role': 'assistant',
                'phase': 'final_answer', 'content': [{'type': 'output_text', 'text': 'OK'}]}],
            'usage': {'input_tokens': 2000, 'input_tokens_details': {'cached_tokens': 1500},
                      'output_tokens': 1, 'total_tokens': 2001},
            'prompt_cache_diagnostics': {'type': 'cache_hit'}}})+'\n\n')


class ResponsesCacheTests(unittest.IsolatedAsyncioTestCase):
    def model(self, **options):
        return DeepSeekModel(**{'api_key': 'test-account', 'base_url': 'https://api.openai.com/v1',
            'model': 'gpt-6.2-sol', 'protocol': 'openai_responses', **options})

    def transport(self, handler):
        client = httpx.AsyncClient
        return patch('glorybond.agent.openai_responses.httpx.AsyncClient', side_effect=lambda **kw:
                     client(transport=httpx.MockTransport(handler), **kw))

    async def asyncTearDown(self):
        event('run.end')

    async def call(self, model, messages, tools, round_index, *, run='cache-test', phase='model'):
        event(phase+'.request', {'round': round_index}, run)
        result = await model.complete(messages, tools, AsyncMock())
        event(phase+'.response', result, run)
        return result

    async def test_discovery_and_latest_facts_preserve_three_request_prefixes(self):
        requests = []
        def handle(request):
            requests.append(json.loads(request.content))
            return response(len(requests))
        event('run.start')
        model = self.model()
        messages = [{'role': 'system', 'content': 'Stable application instructions'},
                    {'role': 'user', 'content': 'First question'}]
        original = copy.deepcopy(messages)
        first_tools, later_tools = [tool('lookup')], [tool('detail'), tool('lookup')]
        tools_before = copy.deepcopy(later_tools)
        with self.transport(handle):
            first = await self.call(model, messages, first_tools, 1)
            self.assertEqual(messages, original)
            messages.extend([first['message'], {'role': 'user', 'content': 'Next question'}])
            second = await self.call(model, messages, later_tools, 2)
            messages.extend([second['message'], {'role': 'user', 'content': 'Third question'}])
            third = await self.call(model, messages, list(reversed(later_tools)), 3)
        a, b, c = requests
        self.assertEqual(a['tools'], b['tools'])
        self.assertEqual(b['tools'], c['tools'])
        self.assertEqual(b['input'][:len(a['input'])], a['input'])
        self.assertEqual(c['input'][:len(b['input'])], b['input'])
        additions = [item for item in c['input'] if item.get('type') == 'additional_tools']
        self.assertEqual(len(additions), 1)
        self.assertEqual(additions[0]['role'], 'developer')
        self.assertEqual([t['name'] for t in additions[0]['tools']], ['detail'])
        self.assertNotIn('runtime_metadata', json.dumps(c['input']))
        facts = json.loads(c['instructions'])['runtime_metadata']
        self.assertEqual(facts['run']['round'], 3)
        self.assertEqual(facts['run']['cumulative_usage']['total_tokens'], 4002)
        self.assertEqual(facts['run']['cumulative_usage']['prompt_cache_hit_tokens'], 3000)
        self.assertEqual(c['prompt_cache_options'], {'comparison_response_id': 'resp_2'})
        self.assertEqual(third['prompt_cache_diagnostics'], {'type': 'cache_hit'})
        self.assertEqual(later_tools, tools_before)
        self.assertTrue(all(p['store'] is False for p in requests))

    async def test_revocation_schema_change_and_context_change_reset_tool_replay(self):
        requests = []
        def handle(request):
            requests.append(json.loads(request.content))
            return response(len(requests))
        event('run.start')
        model, messages = self.model(), [{'role': 'user', 'content': 'Question'}]
        with self.transport(handle):
            for index, tools in enumerate(([tool('a'), tool('b')], [tool('a')],
                                           [tool('a', 'Updated schema meaning')]), 1):
                result = await self.call(model, messages, tools, index)
                messages.extend([result['message'], {'role': 'user', 'content': str(index)}])
            await self.call(model, [{'role': 'user', 'content': 'Different context'}], [tool('c')], 4)
        for request in requests[1:]:
            self.assertFalse(any(i.get('type') == 'additional_tools' for i in request['input']))
            self.assertNotIn('b', [t['name'] for t in request['tools']])
        self.assertEqual(requests[2]['tools'][0]['description'], 'Updated schema meaning')
        self.assertEqual([t['name'] for t in requests[3]['tools']], ['c'])

    async def test_failed_request_does_not_advance_cached_tool_history(self):
        requests = []
        def handle(request):
            requests.append(json.loads(request.content))
            return httpx.Response(503) if len(requests) == 2 else response(len(requests))
        event('run.start')
        model, messages = self.model(), [{'role': 'user', 'content': 'Question'}]
        with self.transport(handle):
            first = await self.call(model, messages, [tool('a')], 1)
            messages.extend([first['message'], {'role': 'user', 'content': 'Next'}])
            with self.assertRaises(ModelUnavailable):
                await self.call(model, messages, [tool('a'), tool('failed')], 2)
            await self.call(model, messages, [tool('a'), tool('good')], 3)
        self.assertEqual(requests[2]['prompt_cache_options']['comparison_response_id'], 'resp_1')
        self.assertNotIn('failed', json.dumps(requests[2]))
        self.assertEqual(requests[2]['input'][-1]['tools'][0]['name'], 'good')

    async def test_concurrent_runs_and_generation_phases_do_not_share_tools(self):
        requests, seen = {}, set()
        ready = asyncio.Event()
        async def handle(request):
            payload = json.loads(request.content)
            facts = json.loads(payload['instructions'])['runtime_metadata']['run']
            label = facts['run_id']
            requests.setdefault(label, []).append(payload)
            seen.add(label)
            if len(seen) == 2:
                ready.set()
            await ready.wait()
            return response(label+'_'+str(len(requests[label])))
        model = self.model()
        async def run(label):
            event('run.start', run=label)
            try:
                messages = [{'role': 'user', 'content': label}]
                first = await self.call(model, messages, [tool(label)], 1, run=label)
                messages.extend([first['message'], {'role': 'user', 'content': 'Next'}])
                await self.call(model, messages, [tool(label), tool(label+'_new')], 2, run=label)
                await self.call(model, messages, [tool(label+'_reply')], 1, run=label, phase='reply.model')
            finally:
                event('run.end', run=label)
        with self.transport(handle):
            await asyncio.gather(run('alpha'), run('beta'))
        for label, values in requests.items():
            self.assertEqual([t['name'] for t in values[1]['tools']], [label])
            self.assertEqual(values[1]['input'][-1]['tools'][0]['name'], label+'_new')
            self.assertEqual([t['name'] for t in values[2]['tools']], [label+'_reply'])
            self.assertNotIn('prompt_cache_options', values[2])

    async def test_account_changes_and_run_end_clear_comparison_state(self):
        requests = []
        def handle(request):
            requests.append(json.loads(request.content))
            return response(len(requests))
        event('run.start')
        messages = [{'role': 'user', 'content': 'Question'}]
        with self.transport(handle):
            await self.call(self.model(), messages, [tool('a')], 1)
            await self.call(self.model(api_key='other-account'), messages, [tool('b')], 2)
            event('run.end')
            event('run.start')
            await self.call(self.model(), messages, [tool('c')], 1)
        self.assertTrue(all('prompt_cache_options' not in p for p in requests))

    async def test_opt_out_and_older_models_keep_their_metadata_contract(self):
        requests = []
        def handle(request):
            requests.append(json.loads(request.content))
            return response(len(requests))
        with self.transport(handle):
            await self.model(include_runtime_metadata=False).complete(
                [{'role': 'user', 'content': 'Question'}], [], AsyncMock())
            await self.model(model='gpt-6.1-sol').complete(
                [{'role': 'user', 'content': 'Question'}], [], AsyncMock())
        self.assertNotIn('instructions', requests[0])
        self.assertNotIn('runtime_metadata', json.dumps(requests[0]))
        self.assertNotIn('instructions', requests[1])
        self.assertIn('runtime_metadata', requests[1]['input'][0]['content'])

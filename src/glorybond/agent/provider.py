"""Streaming chat adapters; credentials are injected, never discovered here."""

import asyncio
import json
import time
from urllib.parse import urlsplit

import httpx

from glorybond.agent.document_inputs import project_documents
from glorybond.agent.image_reader import ImageReader
from glorybond.agent.model_metadata import metadata_messages, model_metadata


DEFAULT_CHAT_MAX_TOKENS = 32768


class ModelOutputLimit(ValueError):
    """A provider-confirmed output limit, not an availability failure."""
    def __init__(self, max_tokens, usage):
        completion = usage.get("completion_tokens")
        reason = (f"达到单轮输出上限（{max_tokens} tokens）" if type(completion) in (int, float) and completion >= max_tokens
                  else "因长度限制被截断（finish_reason=length）")
        super().__init__(f"模型生成{reason}，未返回完整答案或工具调用。")
        self.usage = usage
        self.finish_reason = "length"


class ModelUnavailable(RuntimeError):
    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def provider_unavailable(error):
    if isinstance(error, (httpx.TransportError, TimeoutError, json.JSONDecodeError)):
        return True
    status = getattr(error, "status_code", None)
    if isinstance(error, ModelUnavailable) and status is None:
        return True
    return status in (401, 403, 404, 408, 409, 429) or isinstance(status, int) and status >= 500


def remote_model_options(remote):
    options = dict(remote['public'].get('model_options') or {})
    if options.get('fallback'):
        options['fallback'] = {**options['fallback'], 'api_key': remote['private']['fallback_api_key']}
    if options.get('vision'):
        options['vision'] = {**options['vision'], 'api_key': remote['private']['vision_api_key']}
    return options


def has_image_inputs(messages):
    return any(
        isinstance(message.get('content'), list)
        and any(part.get('type') == 'image_url' for part in message['content'])
        for message in messages
    )


def configure_chat_payload(payload, protocol):
    """Adapt provider-specific thinking and forced tool selection outside the kernel."""
    payload['messages'] = [{key: value for key, value in message.items() if key != 'openai_output'}
                           if 'openai_output' in message else message for message in payload['messages']]
    if protocol != 'ark':
        # Ark ciphertext is provider-specific. Keep it in the stored message,
        # but never forward it after switching back to a text provider.
        payload['messages'] = [
            {key: value for key, value in message.items() if key != 'encrypted_content'}
            if 'encrypted_content' in message else message
            for message in payload['messages']
        ]
    if protocol == 'bailian_kimi':
        payload.pop('thinking', None)
        # Kimi K3 fixes its sampling temperature; business callers may pass a
        # DeepSeek-specific override, which must not reach this provider.
        payload.pop('temperature', None)
        payload.update(enable_thinking=True, preserve_thinking=True)
        payload['messages'] = [dict(message, reasoning_content=message.get('reasoning_content') or '')
                               if message.get('role') == 'assistant' else message
                               for message in payload['messages']]
        choice = payload.get('tool_choice')
        if isinstance(choice, dict):
            name = choice['function']['name']
            payload['tools'] = [tool for tool in payload['tools'] if tool['function']['name'] == name]
            if not payload['tools']:
                raise ValueError('指定工具不在当前授权工具列表中')
            payload['tool_choice'] = 'required'
    elif protocol == 'ark':
        # Ark accepts low/high/xhigh, whereas our shared image contract also
        # carries DeepSeek's auto/original. Adapt only the outgoing snapshot.
        payload['messages'] = [
            {**message, 'content': [
                {**part, 'image_url': {**part['image_url'], 'detail': 'high'}}
                if part.get('type') == 'image_url'
                and part['image_url'].get('detail') in ('auto', 'original') else part
                for part in message['content']
            ]} if isinstance(message.get('content'), list) else message
            for message in payload['messages']
        ]
    return payload


class DeepSeekModel:
    def __init__(
        self,
        *,
        api_key,
        base_url,
        model,
        thinking=True,
        max_tokens=4096,
        vision_model=None,
        image_store=None,
        response_format=None,
        proxy_url=None,
        protocol='deepseek',
        reasoning_effort='medium',
        timeout_seconds=120,
        first_token_timeout_seconds=120,
        fallback=None,
        vision=None,
        documents=None,
        include_runtime_metadata=True,
    ):
        self.api_key, self.base_url, self.model = api_key, base_url.rstrip("/"), model
        self.thinking, self.max_tokens = thinking, max_tokens
        self.vision_model, self.image_store = vision_model or model, image_store
        self.response_format = response_format
        self.proxy_url = proxy_url or None
        self.protocol = protocol
        self.reasoning_effort = reasoning_effort
        self.timeout_seconds = timeout_seconds
        self.first_token_timeout_seconds = first_token_timeout_seconds
        self.fallback = fallback
        self.documents = documents
        self.vision = vision
        self.include_runtime_metadata = include_runtime_metadata
        self.images = ImageReader(image_store, vision, model_factory=DeepSeekModel,
                                  timeout_seconds=vision.get('timeout_seconds', timeout_seconds)) if vision else None

    async def complete_request(self, request, on_delta):
        return await self.complete(
            request.messages, request.tools, on_delta, tool_choice=request.tool_choice
        )

    async def complete(self, messages, tools, on_delta, *, tool_choice="auto"):
        vision_context = {}
        if self.documents:
            messages = self.documents.project_tool_documents(messages)
        if self.images:
            messages, vision_context = self.images.project(messages)
        elif self.image_store:
            messages, vision_context = await asyncio.to_thread(self.image_store.model_messages, messages)
        document_provider = (getattr(self.documents, 'provider', 'deepseek') if self.documents
                             else 'openai' if self.protocol == 'openai_responses' else 'deepseek')
        messages, has_documents = project_documents(messages, provider=document_provider)
        if has_documents:
            if not self.documents or not self.documents.settings:
                raise ValueError("文件引用需要配置对应的文档供应商")
            # Account-scoped files stay on their provider; image references are already text.
            model = DeepSeekModel(**{'timeout_seconds': self.timeout_seconds,
                                    'first_token_timeout_seconds': self.first_token_timeout_seconds,
                                    **self.documents.settings}, thinking=self.thinking, max_tokens=self.max_tokens,
                                  response_format=self.response_format)
            result = await model.complete(messages, tools, on_delta, tool_choice=tool_choice)
            result['vision_context'] = vision_context
            return result
        emitted = False

        async def track_delta(kind, text):
            nonlocal emitted
            if text:
                emitted = True
            await on_delta(kind, text)

        try:
            async with asyncio.timeout(self.timeout_seconds):
                result = await self._complete_once(messages, tools, track_delta, tool_choice=tool_choice)
        except Exception as error:
            if not self.fallback or emitted or not provider_unavailable(error):
                raise
            fallback = DeepSeekModel(**self.fallback, thinking=self.thinking, max_tokens=self.max_tokens,
                                     response_format=self.response_format)
            result = await fallback.complete(messages, tools, on_delta, tool_choice=tool_choice)
            result['failover'] = {'from_model': self.model, 'to_model': fallback.model,
                                  'reason': type(error).__name__, 'status_code': getattr(error, 'status_code', None)}
        result['vision_context'] = vision_context
        return result

    async def _complete_once(self, messages, tools, on_delta, *, tool_choice):
        if self.protocol == 'openai_responses':
            from glorybond.agent.openai_responses import complete_response, supports_cache_updates
            metadata = model_metadata(model=self.model, protocol=self.protocol, max_tokens=self.max_tokens,
                                      messages=messages, tools=tools)
            if self.include_runtime_metadata:
                messages = metadata_messages(messages, metadata,
                    include_facts=not supports_cache_updates(self.model))
            return await complete_response(self, messages, tools, on_delta, tool_choice=tool_choice, metadata=metadata)
        selected_model = self.vision_model if has_image_inputs(messages) else self.model
        payload = {
            "model": selected_model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": self.max_tokens,
            # DeepSeek supports reasoning with automatic tool selection. Only
            # forced/named choices require non-thinking mode in this protocol.
            "thinking": {"type": "enabled" if self.thinking
                         and not (tools and (tool_choice == "required" or isinstance(tool_choice, dict)))
                         else "disabled"},
        }
        if tools and payload["thinking"]["type"] == "enabled":
            # Legacy non-thinking dialogue has no reasoning field. Preserve
            # every existing value, and give older assistant turns an empty one.
            payload["messages"] = [
                {**message, "reasoning_content": message.get("reasoning_content") or ""}
                if message.get("role") == "assistant" else message
                for message in messages
            ]
        if tools:
            payload.update(tools=tools, tool_choice=tool_choice)
        if (self.protocol == "deepseek" and payload["thinking"]["type"] == "enabled"
                and selected_model.rsplit("/", 1)[-1] in {"deepseek-flash", "deepseek-v4-pro",
                    "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"}):
            payload["reasoning_effort"] = self.reasoning_effort
        if self.response_format:
            payload["response_format"] = self.response_format
        configure_chat_payload(payload, self.protocol)
        metadata = model_metadata(model=selected_model, protocol=self.protocol, max_tokens=self.max_tokens,
                                  messages=payload["messages"], tools=payload.get("tools", []))
        if self.include_runtime_metadata:
            payload["messages"] = metadata_messages(payload["messages"], metadata)
        text, reasoning, encrypted, calls, usage, finish = [], [], [], {}, {}, None
        response_model = None
        frames = []
        pending = {"content": "", "reasoning": ""}
        last_emit = time.monotonic()

        async def flush():
            for kind in pending:
                if pending[kind]:
                    await on_delta(kind, pending[kind])
                    pending[kind] = ""

        # Use only the channel's configured proxy; never ambient proxy settings.
        async with asyncio.timeout(self.first_token_timeout_seconds) as first_token_deadline, httpx.AsyncClient(
            trust_env=False, proxy=self.proxy_url, timeout=httpx.Timeout(120, connect=15)
        ) as client:
            async with client.stream(
                "POST",
                self.base_url + "/chat/completions",
                json=payload,
                headers={"Authorization": "Bearer " + self.api_key},
            ) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode(errors="replace")
                    raise ModelUnavailable(
                        f"模型请求失败 HTTP {response.status_code}: "
                        + body.replace(self.api_key, "[redacted]")[:1500], response.status_code
                    )
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    raw = line[6:]
                    if raw == "[DONE]":
                        break
                    item = json.loads(raw)
                    if item.get('error'):
                        raise ModelUnavailable('模型流返回错误')
                    frames.append(item)
                    if isinstance(item.get("model"), str) and item["model"]:
                        response_model = item["model"]
                    usage = item.get("usage") or usage
                    for choice in item.get("choices", []):
                        finish = choice.get("finish_reason") or finish
                        delta = choice.get("delta") or {}
                        if any(delta.get(key) for key in ('content', 'reasoning_content', 'encrypted_content', 'tool_calls')):
                            first_token_deadline.reschedule(None)
                        if self.protocol == 'ark' and delta.get('encrypted_content'):
                            encrypted.append(delta['encrypted_content'])
                        for key, sink in (
                            ("content", text),
                            ("reasoning_content", reasoning),
                        ):
                            if delta.get(key):
                                sink.append(delta[key])
                                pending[
                                    "reasoning"
                                    if key == "reasoning_content"
                                    else "content"
                                ] += delta[key]
                        for call in delta.get("tool_calls") or []:
                            index = call["index"]
                            current = calls.setdefault(
                                index,
                                {
                                    "id": "",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                },
                            )
                            if call.get("id"):
                                current["id"] = call["id"]
                            for key in ("name", "arguments"):
                                current["function"][key] += (
                                    call.get("function") or {}
                                ).get(key) or ""
                    if time.monotonic() - last_emit >= 0.08:
                        await flush()
                        last_emit = time.monotonic()
        await flush()
        if finish == "length":
            # Even syntactically complete calls can belong to a truncated batch.
            # Never execute them, publish a partial answer, or retry on a backup.
            raise ModelOutputLimit(self.max_tokens, usage)
        if finish not in {None, "stop", "tool_calls"}:
            raise ModelUnavailable(f"模型生成未完成（finish_reason={finish}）")
        if not (text or calls) or finish is None:
            raise ModelUnavailable('模型流未完整返回回答或工具调用')
        message = {"role": "assistant", "content": "".join(text)}
        if reasoning:
            message["reasoning_content"] = "".join(reasoning)
        if encrypted:
            message['encrypted_content'] = ''.join(encrypted)
        if calls:
            message["tool_calls"] = [calls[i] for i in sorted(calls)]
        return {
            "message": message,
            "usage": usage,
            "finish_reason": finish,
            "model": response_model or selected_model,
            "runtime_metadata": metadata,
            "provider_host": urlsplit(self.base_url).hostname,
            "request_payload": payload,
            "response_payload": {"stream": True, "frames": frames},
        }

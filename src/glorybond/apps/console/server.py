from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import secrets
import traceback
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, model_validator
import yaml
from dotenv import dotenv_values

from agent_runtime import AgentRuntime, RunRequest
from glorybond.agent.tools.diagnostics import DiagnosticToolRegistry
from glorybond.agent.tool_errors import redact_error
from glorybond.agent.tasks import TaskScheduler
from glorybond.agent.timeouts import application_budget
from glorybond.agent.tools.application import register_application_tools
from glorybond.agent.capabilities import Capabilities, Clock, application_prompt, chat_required_tools, load_catalogs, reference_prompt
from glorybond.agent.provider import DEFAULT_CHAT_MAX_TOKENS, DeepSeekModel, remote_model_options
from glorybond.agent.document_inputs import DeepSeekDocuments, MAX_DOCUMENTS, document_name, read_document_bytes
from glorybond.agent.media_inputs import MediaReader, MediaLimits, media_settings
from glorybond.agent.image_inputs import ImageLimits, ImageStore
from glorybond.agent.local_logs import LocalEventLog
from glorybond.agent.remote import BridgeUnavailable, RemoteBridge, RemoteState
from glorybond.agent.roleplay import RoleplayService
from glorybond.agent.replies import DeliveryHistory, ReplyComposer, ReplyPolicy
from glorybond.agent.identity import local_principal
from glorybond.agent.model_metadata import observe_model_event
from glorybond.agent.chat_context import ChatContextPolicy, ChatModel, chat_metadata, current_message
from glorybond.agent.webpages import WebPageFetcher, WebPageLimits
from glorybond.agent.tools.roleplay import PreferencesArgs, SelectArgs, register_roleplay_tools


class EventBroker:
    def __init__(self, bridge, event_projector=None, local_log=None):
        self.bridge = bridge
        self.event_projector = event_projector
        self.local_log = local_log
        self.events = {}
        self.delivery_history = DeliveryHistory()
        self.condition = asyncio.Condition()

    async def publish(self, event):
        observe_model_event(event)
        if self.event_projector:
            event = self.event_projector(event)
        clean = self.bridge.redact(event)
        if self.local_log and not await self.local_log.record(clean):
            clean["local_log_error"] = self.local_log.last_error
        async with self.condition:
            self.events.setdefault(event["session_id"], []).append(clean)
            self.condition.notify_all()
            self.delivery_history.record(clean)


class ChatInput(BaseModel):
    session_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    message: str = Field(default="", max_length=12000)
    image_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list, max_length=MAX_DOCUMENTS)

    @model_validator(mode="after")
    def nonempty(self):
        if not self.message.strip() and not self.image_ids and not self.document_ids:
            raise ValueError("请提供文字或附件")
        return self


def local_service_settings(document, remote, *, environment, resolve_service):
    """Local profile services use local transport/keys; original keeps inheritance."""
    profiles = document.get('ModelProfiles') or {}
    selected = environment.get('HOK_MODEL_PROFILE') or profiles.get('active', 'original')
    overrides = (profiles.get('profiles') or {}).get(selected, {}) if selected != 'original' else {}
    if not overrides:
        return remote
    public, private = dict(remote['public']), dict(remote['private'])
    public['model_options'] = dict(public.get('model_options') or {})
    public['model_services'] = dict(public.get('model_services') or {})
    for name, section in (('vision', 'VisionAPI'), ('documents', 'DocumentAPI'),
                          ('media_model', 'MediaAPI'), ('asr', 'ASRAPI')):
        if section not in overrides:
            continue
        service = resolve_service(document, environment, section)
        if service:
            private[name + '_api_key'] = service['api_key']
            options = public['model_options'] if name == 'vision' else public['model_services']
            options[name] = {key: value for key, value in service.items() if key != 'api_key'}
    return {**remote, 'public': public, 'private': private}


def local_model_settings(config, remote, *, environment):
    """Resolve Web text credentials and retain the independent shared vision route."""
    overrides = config.get("llm")
    options = remote_model_options(remote)
    vision = options.get('vision')
    if not overrides:
        return {
            **options,
            "api_key": remote["private"]["api_key"],
            "base_url": remote["public"]["base_url"],
            "model": remote["public"]["model"],
            "vision_model": vision['model'] if vision else config.get("vision_model", remote["public"]["model"]),
            "proxy_url": remote["public"].get("proxy_url", ""),
        }
    base_url, key_name = overrides.get("base_url"), overrides.get("api_key_env")
    if not base_url or not key_name:
        raise ValueError("LocalAgent.llm 必须同时配置 base_url 和 api_key_env")
    key = environment.get(key_name)
    if not key:
        raise ValueError(f"本地模型密钥未配置：{key_name}")
    model = overrides.get("model", remote["public"]["model"])
    return {
        **({'vision': vision} if vision else {}),
        **{key: overrides[key] for key in ('protocol', 'reasoning_effort', 'timeout_seconds',
                                          'first_token_timeout_seconds') if key in overrides},
        "api_key": key, "base_url": base_url, "model": model,
        "vision_model": vision['model'] if vision else overrides.get("vision_model", model),
        "proxy_url": overrides.get("proxy_url", ""),
    }


def create_app(*, config_path=None):
    from glorybond.config.paths import project_root
    root = project_root()
    document = yaml.safe_load(Path(config_path or root / "config.yaml").read_text())
    # Import the pure helper by AST, as the worker does, without starting Bot config.
    from glorybond.agent.remote_worker import extracted_functions
    namespace = {}
    extracted_functions(root / 'src/glorybond/config/settings.py',
                        ['_apply_model_profile', '_build_model_service_config'], namespace)
    environment = {**dotenv_values(os.environ.get('HOK_ENV_FILE') or root / '.env'), **os.environ}
    document = namespace['_apply_model_profile'](document, environment)
    config = document.get("LocalAgent", {})
    context_policy = ChatContextPolicy.model_validate(config.get("context", {}))
    token = secrets.token_urlsafe(32)
    shared = root / "resources/agent"
    public = {}
    active_sessions = {}
    uploaded_documents = {}
    image_store = ImageStore(
        root / "file_transfer/agent_inputs", ImageLimits(**config.get("images", {}))
    )
    webpages = WebPageFetcher(WebPageLimits(**config.get("webpages", {})),
                             proxy_url=os.environ.get("HOK_CLASH_PROXY_URL") or document.get("Proxy", {}).get("clash_url"))

    @asynccontextmanager
    async def lifespan(app):
        bridge = RemoteBridge(
            config.get("ssh_host", "Aliyun"),
            config.get("remote_root", "/srv/modules/hok/apps/HOK_QQBot"),
            config.get("remote_python", "/srv/modules/hok/apps/HOK_QQBot/.venv/bin/python"),
            shared,
        )
        state_bridge = RemoteBridge(bridge.host, bridge.root, bridge.python, shared)
        bridge.kpl_config = state_bridge.kpl_config = document.get("AgentKPL")
        try:
            remote = await bridge.start()
            remote = local_service_settings(document, remote, environment=environment,
                                            resolve_service=namespace['_build_model_service_config'])
            async def fetch_page(**args):
                return await bridge.call("web_fetch", **args)
            webpages.page_reader = fetch_page
            await state_bridge.start()
            public.update(remote["public"])
            model_settings = local_model_settings(config, remote, environment=environment)
            for connection in (bridge, state_bridge):
                for key in (model_settings['api_key'], *remote['private'].values()):
                    if isinstance(key, str) and key and key not in connection.secrets:
                        connection.secrets.append(key)
            public.update({name: model_settings[name] for name in ("base_url", "model", "vision_model", "proxy_url")})
            app.state.documents = DeepSeekDocuments(remote)
            app.state.media = MediaReader(root / config.get("media_directory", "data/agent_media"),
                media_settings(remote), limits=MediaLimits(**config.get("media", {})))
            model = DeepSeekModel(
                documents=app.state.documents,
                **model_settings,
                thinking=config.get("thinking", True),
                max_tokens=config.get("max_tokens", DEFAULT_CHAT_MAX_TOKENS),
                image_store=image_store,
            )
            registry = DiagnosticToolRegistry(redactor=lambda value: redact_error(state_bridge.redact(bridge.redact(value))))
            from glorybond.agent.tools.images import register_image_tool
            if model.images:
                model.images.fetcher = webpages
                model.images.local_roots = tuple(Path(p).expanduser().resolve() for p in
                    config.get("image_roots", [root / "resources/agent/images"]))
                register_image_tool(registry, model.images)
            catalogs = load_catalogs(shared, recent_limits=public.get("recent_history_limits"),
                                     kpl_config=public.get("kpl_config"))
            catalogs["references"] = public["references"]["directory"]
            register_application_tools(
                registry, service=Capabilities(bridge, state_bridge), catalogs=catalogs, webpages=webpages,
                documents=app.state.documents,
                document_roots=config.get("document_roots", [root / "resources/agent/documents"]),
                media=app.state.media, media_roots=config.get("media_roots", [root / "resources/agent/media"]),
                image_reader=model.images,
            )
            roles = RoleplayService(
                bridge=state_bridge,
                capabilities=Capabilities(bridge, state_bridge),
                model=model,
                default_role=config.get("default_role", "makise_kurisu"),
            )
            register_roleplay_tools(registry, roles)
            reply_model = DeepSeekModel(
                **model_settings,
                thinking=config.get("thinking", True),
                max_tokens=config.get("max_tokens", DEFAULT_CHAT_MAX_TOKENS),
                response_format={"type": "json_object"},
            )
            app.state.roles = roles
            app.state.principal = local_principal(
                public["references"], config.get("player_key", "")
            )
            public["identity"] = app.state.principal.attributes["identity"]
            log_config = config.get("local_logging", {})
            local_log = LocalEventLog(
                root / log_config.get("directory", "log/glorybond.agent"),
                enabled=log_config.get("enabled", True),
                redactor=bridge.redact,
            )
            app.state.local_log = local_log
            from glorybond.agent.tools.run_history import register_run_history_tool
            register_run_history_tool(registry, log=local_log)
            state = RemoteState(
                state_bridge, event_projector=image_store.project_event, local_log=local_log
            )
            broker = EventBroker(
                bridge, event_projector=image_store.project_event, local_log=local_log
            )
            runtime = AgentRuntime(
                model=ChatModel(model),
                registry=registry,
                state=state,
                output=broker,
                clock=Clock(),
                finalizer=ReplyComposer(
                    model=reply_model,
                    roles=roles,
                    policy=ReplyPolicy(**config.get("reply", {})),
                    delivery_history=broker.delivery_history,
                ),
            )
            app.state.bridge, app.state.runtime, app.state.broker = (
                bridge,
                runtime,
                broker,
            )
            app.state.state_bridge = state_bridge
            system_prompt = (
                "当前是通过已认证SSH连接的本地管理员控制台，群聊查询允许全归档。"
                f"现在时间 {Clock().now()}。英雄历史统计未指定时期时从本赛季 {public.get('season_start')} 开始。"
            )
            app.state.system_prompt = system_prompt
            app.state.catalogs = catalogs

            async def current_prompt(principal=None, query=""):
                snapshot = await bridge.call("reference_snapshot")
                public["references"] = snapshot
                catalogs["references"] = snapshot["directory"]
                if principal is None:
                    principal = local_principal(
                        snapshot, config.get("player_key", "")
                    )
                    app.state.principal = principal
                    public["identity"] = principal.attributes["identity"]
                return (
                    system_prompt
                    + "\n本次请求时间："
                    + Clock().now()
                    + "\n"
                    + reference_prompt(snapshot, user_ids=(principal.user_id,), query=query,
                                       budget=context_policy.reference_tokens)
                    + await roles.context(principal, query, memory_budget=context_policy.memory_tokens)
                    + "\n本轮执行约定：" + application_prompt()
                )

            app.state.current_prompt = current_prompt

            task_scheduler = TaskScheduler(
                runtime=runtime,
                bridge=state_bridge,
                state=state,
                output=broker,
                clock=Clock(),
                prompt_factory=current_prompt,
                budget=application_budget(config.get("budget")),
            )
            app.state.task_scheduler = task_scheduler
            scheduler = asyncio.create_task(task_scheduler.run())
            yield
            scheduler.cancel()
            try:
                await scheduler
            except asyncio.CancelledError:
                pass
            await task_scheduler.close()
            await runtime.close()
        finally:
            await state_bridge.close()
            await bridge.close()

    app = FastAPI(title="Agent Studio", lifespan=lifespan)

    @app.exception_handler(BridgeUnavailable)
    async def bridge_unavailable(request, exc):
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )

    @app.middleware("http")
    async def local_access(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            if request.cookies.get("glorybond.agent") != token:
                return Response(
                    "Local console authentication required", status_code=403
                )
            if request.method != "GET" and request.headers.get("x-local-ui") != "1":
                return Response("Missing local UI header", status_code=403)
            origin = request.headers.get("origin")
            if origin and origin != str(request.base_url).rstrip("/"):
                return Response("Origin rejected", status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    app.mount(
        "/static",
        StaticFiles(directory=Path(__file__).with_name("static")),
        name="static",
    )

    @app.get("/")
    async def index():
        response = HTMLResponse(
            Path(__file__).with_name("static").joinpath("index.html").read_text()
        )
        response.set_cookie("glorybond.agent", token, httponly=True, samesite="strict")
        return response

    @app.get("/api/status")
    async def status():
        connections = await asyncio.gather(app.state.bridge.health(), app.state.state_bridge.health())
        return {
            **public,
            "connections": {"business": connections[0], "state": connections[1]},
            "thinking": config.get("thinking", True),
            "vision_model": public.get("vision_model", config.get("vision_model", public.get("model"))),
            "image_limits": vars(image_store.limits),
            "local_logging": app.state.local_log.status,
            "tools": [
                {"name": t.name, "category": t.category, "description": t.description}
                for t in app.state.runtime.registry.tools.values()
            ],
        }

    @app.post("/api/images")
    async def upload_image(request: Request, name: str = "图片"):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > image_store.limits.max_source_bytes:
                raise HTTPException(413, "图片超过原始文件大小限制")
            data.extend(chunk)
        try:
            return await asyncio.to_thread(image_store.save, bytes(data), name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/documents")
    async def upload_document(request: Request, session_id: str, name: str):
        try:
            name = document_name(name)
            raw = await read_document_bytes(request.stream())
            part = await app.state.documents.upload(name, raw)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        for key, (_, previous) in list(uploaded_documents.items()):
            if previous["expires_at"] <= time.time():
                del uploaded_documents[key]
        handle = secrets.token_hex(16)
        uploaded_documents[handle] = (session_id, part)
        return {"id": handle, "name": name}

    @app.get("/api/images/{image_id}")
    async def input_image(image_id: str):
        try:
            info, data = image_store.load(image_id)
            return Response(data, media_type=info["mime"])
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/sessions/{session_id}")
    async def session(session_id: str):
        events = await app.state.runtime.state.load_events(session_id)
        starts = {event["run_id"] for event in events if event["kind"] == "run.start"}
        ends = {event["run_id"] for event in events if event["kind"] == "run.end"}
        for interrupted in (
            starts
            - ends
            - set(app.state.runtime.active)
            - app.state.task_scheduler.active_run_ids
        ):
            marker = {
                "id": secrets.token_hex(16),
                "run_id": interrupted,
                "session_id": session_id,
                "time": Clock().now(),
                "kind": "run.end",
                "data": {"status": "interrupted"},
                "transient": False,
            }
            await app.state.runtime.state.append_event(session_id, marker)
            await app.state.local_log.record(marker)
            events.append(marker)
        app.state.broker.events.setdefault(session_id, events)
        return {"events": events, "active_run": active_sessions.get(session_id)}

    @app.get("/api/roleplay")
    async def roleplay():
        return {
            "identity": app.state.principal.attributes["identity"],
            **await app.state.roles.manage(app.state.principal),
        }

    @app.post("/api/roleplay/select")
    async def select_role(body: SelectArgs):
        try:
            return await app.state.roles.manage(
                app.state.principal, "select", role_id=body.role_id, target_user_id=body.target_user_id
            )
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/roleplay/preferences")
    async def reply_preferences(body: PreferencesArgs):
        return await app.state.roles.manage(
            app.state.principal,
            "preferences",
            preferences=body.model_dump(exclude_none=True),
        )

    @app.post("/api/chat")
    async def chat(body: ChatInput):
        received_at = time.time()
        if body.session_id in active_sessions:
            raise HTTPException(409, "当前会话仍在执行，可停止后再发送")
        try:
            images = await asyncio.to_thread(image_store.inputs, body.image_ids)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        documents = []
        for handle in dict.fromkeys(body.document_ids):
            saved = uploaded_documents.get(handle)
            if not saved or saved[0] != body.session_id or saved[1]["expires_at"] <= time.time():
                raise HTTPException(422, "本会话的文件引用无效或已过期，请重新添加")
            documents.append(saved[1])
        message = body.message.strip() or ("请分析所附资料。" if documents else "请分析这些图片。")
        run_id = secrets.token_hex(16)
        async def log_request(kind, data):
            await app.state.local_log.record({
                "id": secrets.token_hex(16), "run_id": run_id,
                "session_id": body.session_id, "time": Clock().now(),
                "kind": kind, "data": data, "transient": False,
            })

        await log_request("request.received", body.model_dump())
        try:
            prompt = await app.state.current_prompt(query=message)
            role_name = (await app.state.roles.manage(app.state.principal))["selected"]["name"]
            if body.session_id in active_sessions:
                raise HTTPException(409, "当前会话仍在执行，可停止后再发送")
        except Exception as exc:
            await log_request("request.failed", {
                **body.model_dump(), "error": str(exc),
                "type": type(exc).__name__, "traceback": traceback.format_exc(),
            })
            raise
        principal = app.state.principal
        request = RunRequest(
            run_id=run_id,
            user_message=message,
            budget=application_budget(config.get("budget")),
            images=images,
            conversation_id=body.session_id,
            principal=principal,
            system_prompt=prompt,
            required_tools=chat_required_tools(),
            metadata={"role_name": role_name, "document_names": [doc["name"] for doc in documents], "message_timestamp": received_at, "chat_context": chat_metadata(
                current=current_message(message, actor={"user_id": principal.user_id,
                    "name": principal.attributes.get("identity", {}).get("name", "")}, images=images, documents=documents),
                context_count=0, policy=context_policy.model_dump(),
                user_id=principal.user_id, timestamp=received_at)},
        )
        run_id = app.state.runtime.submit(request)
        active_sessions[body.session_id] = run_id
        task = app.state.runtime.active[run_id]
        task.add_done_callback(lambda _: active_sessions.pop(body.session_id, None))
        return {"run_id": run_id}

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel(run_id: str):
        return {"cancelled": await app.state.runtime.cancel(run_id)}

    @app.get("/api/events/{session_id}")
    async def events(session_id: str, request: Request):
        broker = app.state.broker
        last = request.headers.get("last-event-id") or request.query_params.get("after")
        if session_id not in broker.events:
            broker.events[session_id] = await app.state.runtime.state.load_events(
                session_id
            )
        existing = broker.events[session_id]
        offset = (
            next((i + 1 for i, e in enumerate(existing) if e["id"] == last), 0)
            if last
            else 0
        )

        async def generate():
            nonlocal offset
            while not await request.is_disconnected():
                current = broker.events.get(session_id, [])
                while offset < len(current):
                    event = current[offset]
                    offset += 1
                    yield f"id: {event['id']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                try:
                    async with broker.condition:
                        await asyncio.wait_for(broker.condition.wait(), 10)
                except TimeoutError:
                    yield ": keepalive\n\n"

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.get("/api/artifacts/{artifact_id}")
    async def artifact(artifact_id: str):
        if len(artifact_id) != 32 or any(
            c not in "0123456789abcdef" for c in artifact_id
        ):
            raise HTTPException(404)
        value = await app.state.bridge.call("artifact", artifact_id=artifact_id)
        if not value:
            raise HTTPException(404, "产物已过期")
        raw = base64.b64decode(value)
        mime = (
            "image/png"
            if raw.startswith(b"\x89PNG")
            else "image/jpeg"
            if raw.startswith(b"\xff\xd8")
            else "image/webp"
            if raw.startswith(b"RIFF")
            else None
        )
        if not mime:
            raise HTTPException(415, "不支持的图片格式")
        return Response(raw, media_type=mime)

    return app

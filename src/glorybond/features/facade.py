
from glorybond.common import *
from glorybond.config.settings import *
from glorybond import runtime as dmc

_BATTLE_INVISIBLE_DISABLED_QIDS_REDIS_KEY = "hok:battle:invisible_disabled_qids"
_GROUP_CHAT_HISTORY_REDIS_PREFIX = "hok:chat:group:"


def _agent_chat_ignore_key(group_id):
    group = str(group_id)
    if not re.fullmatch(r"[1-9][0-9]{0,19}", group):
        raise ValueError("忽略名单需要有效的当前群号")
    return REDIS_KEY_CHAT_IGNORED_USERS_PREFIX + group


def is_agent_chat_ignored(user_id, group_id=None):
    """Read durable group state on every foreground request; private chat is separate."""
    if group_id is None:
        return False
    user = str(user_id)
    if not re.fullmatch(r"[1-9][0-9]{0,19}", user):
        raise ValueError("忽略检查需要真实发送者QQ")
    return bool(dmc.redis_deamon.sismember(_agent_chat_ignore_key(group_id), user))


def _agent_chat_ignore_store(action, user_id, group_id):
    key = _agent_chat_ignore_key(group_id)
    if action == "list":
        users = sorted((value.decode() if isinstance(value, bytes) else str(value)
                        for value in dmc.redis_deamon.smembers(key)), key=int)
        return {"group_id": group_id, "users": [{"user_id": user, "name": qid2nick(user) or None} for user in users]}
    changed = (dmc.redis_deamon.sadd(key, user_id) if action == "ignore"
               else dmc.redis_deamon.srem(key, user_id))
    return {"group_id": group_id, "user_id": user_id, "ignored": action == "ignore", "changed": bool(changed)}


async def agent_chat_ignore_operation(arguments, context):
    from glorybond.apps.qq.agent.ignored_users import ChatIgnoreArgs, chat_ignore_group

    group = chat_ignore_group(context)
    args = ChatIgnoreArgs.model_validate(arguments)
    users = [context.principal.user_id]
    if args.action == "ignore" and args.user_id not in users:
        users.append(args.user_id)
    for user in users:
        snapshot = await agent_read_group_member_profile(group_id=group, user_id=user, include_avatar=False)
        profile = snapshot["profile"]
        if str(profile.get("group_id")) != group or str(profile.get("user_id")) != user:
            raise PermissionError("未确认操作者或目标为当前群成员，未修改忽略名单")
    return await asyncio.to_thread(_agent_chat_ignore_store, args.action, args.user_id, group)


def automation_policy():
    from glorybond.agent.automation import AutomationPolicy
    return AutomationPolicy.model_validate(confs.get("QQAgent", {}).get("automation", {}))


def automation_actions():
    if dmc.automation_action_catalog is None:
        from glorybond.features.automation import build_actions
        dmc.automation_action_catalog = build_actions()
    return dmc.automation_action_catalog


def agent_register_automation_action(name, **spec):
    """Explicit startup extension; never accept handler paths from a model."""
    from glorybond.agent.function_calls import assert_outside_function
    assert_outside_function()
    automation_actions().register(name, **spec)


def automation_owner_allowed(rule, *, disabled=None):
    owner = str(rule["owner_id"])
    return (automation_policy().enabled and confs.get("QQAgent", {}).get("enabled", True)
        and owner in {str(value) for value in qid.values()}
        and owner not in (set(get_battle_invisible_disabled_qids()) if disabled is None else disabled)
        and (not dmc.repair or owner == str(confs["QQBot"]["super_qid"])))


def automation_effective_scopes(rule):
    from glorybond.apps.qq.agent.service import qq_principal
    channel, recipient = rule["scope"].split(":", 1)
    current = qq_principal(rule["owner_id"], recipient if channel == "group" else None, "",
        admin_id=confs["QQBot"]["super_qid"], bot_id=confs["QQBot"]["bot_qid"],
        references={"context": {"catalogs": {}}})
    return set(current.scopes) & set(rule["scopes"])


def _automation_scope(principal):
    user = str(principal.user_id)
    delivery = principal.attributes.get("delivery", {})
    channel, recipient = delivery.get("channel"), str(delivery.get("recipient_id", ""))
    if ("automation.use" not in principal.scopes or delivery.get("platform") != "qq"
            or not re.fullmatch(r"[1-9][0-9]{0,19}", user)
            or not re.fullmatch(r"[1-9][0-9]{0,19}", recipient)):
        raise PermissionError("事件规则需要可信QQ身份和会话范围")
    if channel == "group" and str(principal.attributes.get("chat", {}).get("group_id")) == recipient:
        return "group:" + recipient
    if channel == "private" and recipient == user:
        return "private:" + user
    raise PermissionError("事件规则不能改变当前群或私聊目的地")


def _automation_rules(scope, *, include_state=False):
    rules = [json.loads(raw) for raw in dmc.redis_deamon.hvals(REDIS_KEY_AUTOMATION_PREFIX + "rules:" + scope)]
    for rule in rules:
        if not include_state:
            continue
        state = dmc.redis_deamon.hgetall(REDIS_KEY_AUTOMATION_PREFIX + "rule_state:" + rule["id"])
        state = {(key.decode() if isinstance(key, bytes) else key): value for key, value in state.items()}
        for field in ("run_count", "last_triggered"):
            if field in state:
                rule[field] = int(state[field])
        if state.get("last_execution_id"):
            value = state["last_execution_id"]
            rule["last_execution_id"] = value.decode() if isinstance(value, bytes) else value
    return rules


def _automation_job(identifier):
    fields = dmc.redis_deamon.hgetall(REDIS_KEY_AUTOMATION_PREFIX + "execution:" + identifier)
    fields = {(key.decode() if isinstance(key, bytes) else key): value for key, value in fields.items()}
    if not fields:
        return None
    job = json.loads(fields["payload"])
    for name in ("status", "lease_token"):
        if name in fields:
            job[name] = fields[name].decode() if isinstance(fields[name], bytes) else fields[name]
    if "deadline" in fields:
        job["deadline"] = int(fields["deadline"])
    return job


def _automation_public(rule):
    result = {key: rule.get(key) for key in ("id", "definition", "created_at", "expires_at", "run_count", "last_triggered")}
    result["creator"] = {"user_id": rule["owner_id"], "name": qid2nick(rule["owner_id"])}
    if result["definition"]["action"]["type"] == "send_media":
        result["definition"] = json.loads(json.dumps(result["definition"]))
        media = result["definition"]["action"]["arguments"]
        result["media"] = {key: media[key] for key in ("kind", "animated") if key in media}
        result["definition"]["action"]["arguments"] = {}
    identifier = rule.get("last_execution_id")
    if identifier:
        job = _automation_job(identifier)
        result["last_execution"] = {"id": identifier, "status": job["status"] if job else "expired"}
    return result


def _automation_source_authors(source):
    if source == "bili_video":
        return [{"author_id": str(item["up_mid"]), "author_name": item["up_name"]}
                for item in _bili_video_subscribers_by_up().values() if item["up_mid"]]
    if source == "x_subscription":
        authors = {str(item["id"]): {"author_id": str(item["id"]), "author_name": item["username"],
                    "display_name": item.get("name") or item["username"]} for item in _x_subscriptions()}
        return list(authors.values())
    return []


def automation_rule_operation(action, arguments, *, principal, run_id, message_id=None):
    from glorybond.agent.automation import RuleDefinition
    from glorybond.time import current_epoch_seconds
    import hashlib
    import uuid

    policy = automation_policy()
    if not policy.enabled:
        raise PermissionError("事件规则功能已关闭")
    scope = _automation_scope(principal)
    if not automation_owner_allowed({"owner_id": principal.user_id}):
        raise PermissionError("当前身份、休眠或维修状态不允许管理规则")
    group_scope = scope.startswith("group:")
    rules = [rule for rule in _automation_rules(scope, include_state=True)
             if rule.get("scope") == scope and (group_scope or rule["owner_id"] == principal.user_id)]
    if action == "actions":
        current_push_group = scope == "group:" + str(confs["QQBot"]["group_qid"])
        return {"actions": automation_actions().describe(principal.scopes),
                "sources": {source: _automation_source_authors(source) if current_push_group else []
                            for source in ("bili_video", "x_subscription")},
                "notice": "仅当前会话；规则只匹配保存后的消息。B站/X条件不自动新增内容订阅。"}
    if action == "list":
        return {"rules": [_automation_public(rule) for rule in rules]}
    identifier = arguments.get("rule_id")
    old = next((rule for rule in rules if rule["id"] == identifier), None) if identifier else None
    if identifier and old is None:
        raise PermissionError("规则不存在或不属于当前群/本人私聊")
    if old and old["owner_id"] != principal.user_id:
        raise PermissionError("仅规则设置者本人可以修改、暂停或删除该规则")
    key = REDIS_KEY_AUTOMATION_PREFIX + "rules:" + scope
    if action == "delete":
        script = """
        local raw = redis.call('HGET', KEYS[1], ARGV[1])
        if not raw then return 0 end
        local rule = cjson.decode(raw)
        if rule.scope ~= ARGV[2] or rule.owner_id ~= ARGV[3] or rule.revision ~= ARGV[4] then return -2 end
        redis.call('DEL', KEYS[2]); return redis.call('HDEL', KEYS[1], ARGV[1])
        """
        result = dmc.redis_deamon.eval(script, 2, key,
            REDIS_KEY_AUTOMATION_PREFIX + "rule_state:" + identifier,
            identifier, scope, principal.user_id, old["revision"])
        if result == -2:
            raise ValueError("规则已并发改变，请重新查询")
        return {"deleted": bool(result), "id": identifier}
    if action != "save":
        raise ValueError("未知规则操作")
    definition = RuleDefinition.model_validate(arguments["definition"])
    if definition.condition.sender_name:
        sender = _user_helpers_business.resolve_chat_qq_ids(players=[definition.condition.sender_name])[0]
        if definition.condition.sender_id and definition.condition.sender_id != sender:
            raise ValueError("发送者昵称与QQ不一致，请核对目标后保存")
        definition.condition.sender_id = sender
        definition.condition.sender_name = None
        definition = RuleDefinition.model_validate(definition.model_dump())
    if definition.action.type == "send_media" and not definition.action.arguments:
        if not old or old["definition"]["action"]["type"] != "send_media":
            raise ValueError("新媒体规则必须绑定本次消息或引用中的素材")
        definition.action.arguments = dict(old["definition"]["action"]["arguments"])
    saved_scopes = old["scopes"] if old else sorted(principal.scopes)
    automation_actions().validate(definition.action, definition.condition.event,
                                 set(saved_scopes) & set(principal.scopes))
    if scope.startswith("private:") and definition.action.type == "append_owner_mention":
        raise ValueError("私聊不能使用原生群提及动作")
    if definition.condition.source in {"bili_video", "x_subscription"}:
        source = definition.condition.source
        if scope != "group:" + str(confs["QQBot"]["group_qid"]):
            raise PermissionError("B站/X当前仅向配置的推送群发送，请在该群管理规则")
        condition = definition.condition
        if condition.author_name or condition.author_id:
            query = (condition.author_name or "").casefold()
            if source == "x_subscription":
                query = query.lstrip("@＠")
            authors = [item for item in _automation_source_authors(source)
                       if (not condition.author_id or condition.author_id == item["author_id"])
                       and (not condition.author_name or query == item["author_name"].casefold())]
            if len(authors) != 1:
                raise ValueError("未唯一匹配已订阅作者，请先读取动作目录确认账号；规则不会新增内容订阅")
            condition.author_id, condition.author_name = authors[0]["author_id"], None
    body = definition.model_dump(mode="json")
    if old and old["definition"] == body:
        return {"changed": False, "rule": _automation_public(old)}
    now = current_epoch_seconds()
    identifier = identifier or hashlib.sha256((scope + ":" + principal.user_id + ":" +
        json.dumps(body, ensure_ascii=False, sort_keys=True)).encode()).hexdigest()[:32]
    duplicate = next((rule for rule in rules if rule["id"] == identifier), None)
    if not old and duplicate:
        return {"changed": False, "rule": _automation_public(duplicate)}
    owner_id = old["owner_id"] if old else principal.user_id
    rule = {"id": identifier, "scope": scope, "owner_id": owner_id,
        "definition": body, "revision": uuid.uuid4().hex, "scopes": saved_scopes,
        "created_at": old["created_at"] if old else now, "creation_run_id": run_id,
        "creation_event_id": f"qq:{scope}:{message_id}" if message_id is not None else None,
        "expires_at": now + definition.expires_after_seconds if definition.expires_after_seconds else None,
        "run_count": old.get("run_count", 0) if old else 0}
    script = """
    local raw = redis.call('HGET', KEYS[1], ARGV[1])
    if raw then
      local old = cjson.decode(raw)
      if old.owner_id ~= ARGV[3] or old.scope ~= ARGV[7] then return -1 end
      if old.revision ~= ARGV[4] then return -2 end
    else
      if ARGV[4] ~= '' then return -2 end
      if redis.call('HLEN', KEYS[1]) >= tonumber(ARGV[5]) then return -3 end
      local count = 0
      for _, value in ipairs(redis.call('HVALS', KEYS[1])) do
        if cjson.decode(value).owner_id == ARGV[3] then count = count + 1 end
      end
      if count >= tonumber(ARGV[6]) then return -3 end
    end
    redis.call('HSET', KEYS[1], ARGV[1], ARGV[2]); return 1
    """
    result = dmc.redis_deamon.eval(script, 1, key, identifier, json.dumps(rule, ensure_ascii=False),
        principal.user_id, old["revision"] if old else "", policy.max_rules_per_scope, policy.max_rules_per_owner, scope)
    if result != 1:
        raise ValueError("规则已并发改变，请重新查询" if result == -2 else "规则数量超限或未获授权")
    return {"changed": True, "rule": _automation_public(rule)}


def automation_publish_event(event):
    """Atomically reserve matches and persist work; never invoke a model here."""
    from glorybond.agent.automation import matches
    from glorybond.time import current_epoch_seconds
    import hashlib

    policy = automation_policy()
    if not policy.enabled:
        return []
    scope = event["scope"]
    if not re.fullmatch(r"(?:group|private):[1-9][0-9]{0,19}", scope):
        raise ValueError("无效事件范围")
    now = current_epoch_seconds()
    accepted = []
    allowed = {}
    disabled = None
    for rule in _automation_rules(scope):
        if not matches(rule, event, max_depth=policy.max_chain_depth):
            continue
        if disabled is None:
            disabled = set(get_battle_invisible_disabled_qids())
        if rule["owner_id"] not in allowed:
            allowed[rule["owner_id"]] = automation_owner_allowed(rule, disabled=disabled)
        if not allowed[rule["owner_id"]]:
            continue
        identifier = hashlib.sha256((rule["id"] + ":" + event["id"]).encode()).hexdigest()[:32]
        immediate = rule["definition"]["action"]["type"] == "append_owner_mention"
        job = {"id": identifier, "rule": rule, "event": event, "status": "queued" if immediate else "pending"}
        root = hashlib.sha256((event.get("root_id") or event["id"]).encode()).hexdigest()
        script = """
        local raw = redis.call('HGET', KEYS[1], ARGV[1])
        if not raw or redis.call('EXISTS', KEYS[2]) == 1 then return 0 end
        local rule = cjson.decode(raw)
        local now = tonumber(ARGV[3])
        if rule.revision ~= ARGV[2] or not rule.definition.enabled then return 0 end
        if rule.expires_at ~= cjson.null and rule.expires_at and rule.expires_at <= now then return 0 end
        local last = tonumber(redis.call('HGET', KEYS[5], 'last_triggered'))
        local count = tonumber(redis.call('HGET', KEYS[5], 'run_count') or '0')
        if last and now - last < rule.definition.cooldown_seconds then return 0 end
        if rule.definition.max_runs ~= cjson.null and rule.definition.max_runs and count >= rule.definition.max_runs then return 0 end
        if tonumber(redis.call('GET', KEYS[4]) or '0') >= tonumber(ARGV[7]) then return 0 end
        if ARGV[6] ~= '1' and redis.call('ZCARD', KEYS[3]) >= tonumber(ARGV[8]) then return 0 end
        redis.call('INCR', KEYS[4]); redis.call('EXPIRE', KEYS[4], ARGV[4])
        local job = cjson.decode(ARGV[5])
        redis.call('HSET', KEYS[5], 'run_count', count + 1, 'last_triggered', now, 'last_execution_id', job.id)
        redis.call('HSET', KEYS[2], 'payload', ARGV[5], 'status', job.status)
        redis.call('EXPIRE', KEYS[2], ARGV[4])
        if ARGV[6] ~= '1' then redis.call('ZADD', KEYS[3], now, job.id)
        else
          redis.call('HSET', KEYS[2], 'deadline', ARGV[9])
          redis.call('ZADD', KEYS[6], ARGV[9], job.id)
        end
        return 1
        """
        result = dmc.redis_deamon.eval(script, 6, REDIS_KEY_AUTOMATION_PREFIX + "rules:" + scope,
            REDIS_KEY_AUTOMATION_PREFIX + "execution:" + identifier, REDIS_KEY_AUTOMATION_PREFIX + "pending",
            REDIS_KEY_AUTOMATION_PREFIX + "root:" + root, REDIS_KEY_AUTOMATION_PREFIX + "rule_state:" + rule["id"],
            REDIS_KEY_AUTOMATION_PREFIX + "active",
            rule["id"], rule["revision"], now,
            policy.execution_ttl_seconds, json.dumps(job, ensure_ascii=False), int(immediate),
            policy.max_actions_per_root, policy.max_pending, now + policy.agent_timeout_seconds + 300)
        if result == 1:
            accepted.append(job)
    return accepted


def automation_current_rule(job):
    from glorybond.time import current_epoch_seconds
    saved = job["rule"]
    raw = dmc.redis_deamon.hget(REDIS_KEY_AUTOMATION_PREFIX + "rules:" + saved["scope"], saved["id"])
    rule = json.loads(raw) if raw else None
    if (rule and rule["revision"] == saved["revision"] and rule["definition"]["enabled"]
            and (not rule.get("expires_at") or rule["expires_at"] > current_epoch_seconds())):
        return rule
    return None


def automation_claim_jobs():
    from glorybond.time import current_epoch_seconds
    import uuid
    policy, now = automation_policy(), current_epoch_seconds()
    pending, active = REDIS_KEY_AUTOMATION_PREFIX + "pending", REDIS_KEY_AUTOMATION_PREFIX + "active"
    for identifier in dmc.redis_deamon.zrangebyscore(active, "-inf", now, start=0, num=policy.batch_size):
        identifier = identifier.decode() if isinstance(identifier, bytes) else identifier
        automation_finish({"id": identifier}, "unknown", expired_at=now)
    jobs = []
    for identifier in dmc.redis_deamon.zrange(pending, 0, policy.batch_size - 1):
        identifier = identifier.decode() if isinstance(identifier, bytes) else identifier
        script = """
        if redis.call('ZREM', KEYS[1], ARGV[1]) == 0 then return nil end
        local raw = redis.call('HGET', KEYS[2], 'payload'); if not raw then return nil end
        if redis.call('HGET', KEYS[2], 'status') ~= 'pending' then return nil end
        redis.call('HSET', KEYS[2], 'status', 'running', 'lease_token', ARGV[2], 'deadline', ARGV[3])
        redis.call('ZADD', KEYS[3], ARGV[3], ARGV[1]); return raw
        """
        token, deadline = uuid.uuid4().hex, now + policy.agent_timeout_seconds + 300
        raw = dmc.redis_deamon.eval(script, 3, pending, REDIS_KEY_AUTOMATION_PREFIX + "execution:" + identifier,
            active, identifier, token, deadline)
        if raw:
            jobs.append({**json.loads(raw), "status": "running", "lease_token": token, "deadline": deadline})
    return jobs


def automation_finish(job, status, *, expired_at=None):
    script = """
    if redis.call('EXISTS', KEYS[1]) == 0 then redis.call('ZREM', KEYS[2], ARGV[1]); return 0 end
    local status = redis.call('HGET', KEYS[1], 'status')
    if ARGV[4] ~= '' then
      local deadline = tonumber(redis.call('HGET', KEYS[1], 'deadline'))
      if not deadline or deadline > tonumber(ARGV[4]) then return 0 end
    elseif ARGV[3] ~= '' and redis.call('HGET', KEYS[1], 'lease_token') ~= ARGV[3] then return 0 end
    if status ~= 'running' and status ~= 'queued' and not (status == 'unknown' and ARGV[2] == 'sent') then return 0 end
    if status == 'queued' and ARGV[2] == 'completed' then return 0 end
    redis.call('HSET', KEYS[1], 'status', ARGV[2])
    redis.call('ZREM', KEYS[2], ARGV[1]); return 1
    """
    return dmc.redis_deamon.eval(script, 2, REDIS_KEY_AUTOMATION_PREFIX + "execution:" + job["id"],
        REDIS_KEY_AUTOMATION_PREFIX + "active", job["id"], status, job.get("lease_token", ""),
        expired_at if expired_at is not None else "")


def automation_enqueue_action(job, payload):
    """Reserve the outgoing action and enqueue it in one DB0 transaction."""
    script = """
    local raw = redis.call('HGET', KEYS[1], 'payload'); if not raw then return 0 end
    local job = cjson.decode(raw)
    local current = redis.call('HGET', KEYS[4], job.rule.id)
    if not current then return 0 end
    local rule = cjson.decode(current)
    if not rule.definition.enabled or rule.revision ~= job.rule.revision then return 0 end
    if redis.call('HGET', KEYS[1], 'status') ~= 'running' or redis.call('HGET', KEYS[1], 'lease_token') ~= ARGV[2] then return 0 end
    redis.call('LPUSH', KEYS[2], ARGV[3])
    redis.call('HSET', KEYS[1], 'status', 'queued')
    return 1
    """
    return dmc.redis_deamon.eval(script, 4, REDIS_KEY_AUTOMATION_PREFIX + "execution:" + job["id"],
        REDIS_KEY_MESSAGE_OUTBOUND_QUEUE, REDIS_KEY_AUTOMATION_PREFIX + "active",
        REDIS_KEY_AUTOMATION_PREFIX + "rules:" + job["rule"]["scope"], job["id"], job["lease_token"],
        json.dumps(payload, ensure_ascii=False))


async def agent_automation_operation(action, arguments, context):
    scope = _automation_scope(context.principal)
    if scope.startswith("group:"):
        await agent_read_group_member_profile(group_id=scope.split(":", 1)[1],
            user_id=context.principal.user_id, include_avatar=False)
        sender = arguments.get("definition", {}).get("condition", {}).get("sender_id")
        if action == "save" and sender and sender != context.principal.user_id:
            await agent_read_group_member_profile(group_id=scope.split(":", 1)[1], user_id=sender, include_avatar=False)
    return await asyncio.to_thread(automation_rule_operation, action, arguments,
        principal=context.principal, run_id=context.request.run_id,
        message_id=context.request.metadata.get("message_id"))


async def automation_tick():
    from glorybond.features.automation import execute_job
    if not automation_policy().enabled:
        return
    jobs = await asyncio.to_thread(automation_claim_jobs)

    async def perform(job):
        try:
            async with asyncio.timeout(automation_policy().agent_timeout_seconds + 15):
                await execute_job(job)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            await asyncio.to_thread(automation_finish, job, "unknown")
            log_message(f"AUTOMATION_ACTION_FAILED: execution={job['id']} error_type={type(error).__name__}")

    await asyncio.gather(*(perform(job) for job in jobs))


def service_health_redis(timeout):
    """PING the same DB0 connection settings with a separate bounded pool."""
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    source = dmc.redis_deamon.connection_pool
    options = {**source.connection_kwargs, "socket_connect_timeout": timeout,
               "socket_timeout": timeout, "retry": Retry(NoBackoff(), 0), "retry_on_timeout": False}
    pool = redis.ConnectionPool(connection_class=source.connection_class, **options)
    try:
        with redis.Redis(connection_pool=pool) as client:
            return ("ok", "DB0 PING 通过") if client.ping() else ("error", "PING 返回异常")
    finally:
        pool.disconnect()


async def service_health_check():
    """Manually check configured services; never start an agent or run AI tools."""
    from glorybond.integrations import api as zapi
    from glorybond.storage import database as zdb, files as zfile
    from glorybond.time import monotonic_seconds
    from glorybond.features.health import http_targets, format_report
    from glorybond.apps.qq.profiles import service_health_status

    if not dmc.service_health_lock.acquire(blocking=False):
        return ["服务连通性检查正在进行，请等待本次结果。"]
    tasks = []
    try:
        started = monotonic_seconds()
        timeout = max(1, min(10, float(service_health_config.get("timeout_seconds", 4))))
        total_timeout = max(timeout + 1, min(60, float(service_health_config.get("total_timeout_seconds", 30))))
        semaphore = asyncio.Semaphore(max(1, min(12, int(service_health_config.get("concurrency", 6)))))
        jobs = []

        def job(name, category, call):
            jobs.append((name, category, call))

        job("Redis", "本地依赖", lambda: asyncio.to_thread(service_health_redis, timeout))
        job("PostgreSQL 业务身份", "本地依赖", lambda: asyncio.to_thread(zdb.service_health_ping, timeout=timeout))
        job("PostgreSQL 聊天只读身份", "本地依赖",
            lambda: asyncio.to_thread(zdb.service_health_ping, readonly=True, timeout=timeout))
        job("QQ / OneBot", "本地依赖", service_health_status)

        async def worker_health(attribute):
            service = dmc.qq_agent_service
            if service is None or not getattr(service, attribute, None):
                return "skip", "QQ Agent 未启动，本次不自动启动"
            result = await getattr(service, attribute).health()
            return ("ok", "worker RPC 与 Redis PING 通过") if result.get("connected") is True else ("error", "worker 健康检查失败")

        for name, attribute in (("Agent 业务 worker", "bridge"), ("Agent 状态 worker", "state_bridge")):
            job(name, "本地依赖", lambda attribute=attribute: worker_health(attribute))

        units = service_health_config.get("systemd_units", [])

        async def systemd():
            rows = await asyncio.to_thread(zfile.service_health_systemd, units, timeout)
            return [dict(name=name, category="服务器进程", status=status, detail=detail) for name, status, detail in rows]

        job("systemd", "服务器进程", systemd)
        targets = http_targets(confs, chat_api_config, aliyun_search_config, clash_proxy_url, qq_profile_config)
        if clash_proxy_url:
            targets.insert(0, dict(name="Clash 监听", category="本地依赖", url=clash_proxy_url,
                                   proxy="", check="proxy"))
        for target in targets:
            job(target["name"], target["category"], lambda target=target: zapi.service_health_http(target, timeout))

        async def probe(name, category, call):
            async with semaphore:
                began = monotonic_seconds()
                try:
                    result = await asyncio.wait_for(call(), timeout=timeout + 1)
                    if isinstance(result, list):
                        return result
                    status, detail = result
                except TimeoutError:
                    status, detail = "error", "最小读操作超时，未重试"
                except Exception as error:
                    # Do not echo transport errors: they may contain credentials/DSNs.
                    status, detail = "error", f"最小读操作失败（{type(error).__name__}）"
                return [dict(name=name, category=category, status=status, detail=detail,
                             ms=round((monotonic_seconds() - began) * 1000))]

        tasks = [asyncio.create_task(probe(*item)) for item in jobs]
        done, pending = await asyncio.wait(tasks, timeout=total_timeout)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        results = []
        for item, task in zip(jobs, tasks):
            if task in done:
                results.extend(task.result())
            else:
                results.append(dict(name=item[0], category=item[1], status="warn", detail="总检查时间已到，此项未完成"))
        return format_report(results, monotonic_seconds() - started)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        dmc.service_health_lock.release()


def _forward_delivery_key(delivery_id):
    if not re.fullmatch(r"[A-Za-z0-9:_-]{1,160}", str(delivery_id or "")):
        raise ValueError("Invalid forward delivery ID")
    return REDIS_KEY_FORWARD_DELIVERY_PREFIX + delivery_id


def forward_delivery_status(delivery_id):
    return dmc.redis_deamon.get(_forward_delivery_key(delivery_id))


def enqueue_forward_message(payload, *, delivery_id, ttl):
    """Atomically reserve an edition and persist its entire outbound message in DB0."""
    key = _forward_delivery_key(delivery_id)
    if int(ttl) <= 0:
        raise ValueError("Forward delivery TTL must be positive")
    return dmc.redis_deamon.eval(
        "if redis.call('exists', KEYS[1]) == 1 then return 0 end "
        "redis.call('lpush', KEYS[2], ARGV[1]); "
        "redis.call('set', KEYS[1], 'queued', 'EX', ARGV[2]); return 1",
        2, key, REDIS_KEY_MESSAGE_OUTBOUND_QUEUE, json.dumps(payload, ensure_ascii=False), int(ttl),
    )


def finish_forward_delivery(delivery_id, status):
    """Record the real adapter outcome; a failed/unknown send is not replayed blindly."""
    if status not in {"sent", "failed"}:
        raise ValueError("Invalid forward delivery status")
    return dmc.redis_deamon.eval(
        "if redis.call('get', KEYS[1]) == 'queued' then "
        "return redis.call('set', KEYS[1], ARGV[1], 'KEEPTTL') end return 0",
        1, _forward_delivery_key(delivery_id), status,
    )


def ai_daily_check_and_push():
    from glorybond.features.chat.daily import ai_daily_check_and_push as impl
    return impl()


def _redis_get_json(key, default=None):
    raw = dmc.redis_deamon.get(key)
    if not raw:
        return default
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    return json.loads(raw)


def recent_emoji_messages(user_id, group_id, limit=8):
    """Read only this speaker's recent speech in the trusted source group."""
    user, group = str(user_id), str(group_id or "")
    if not group:
        return []
    if not user.isascii() or not user.isdecimal() or not group.isascii() or not group.isdecimal() or int(group) <= 0:
        raise ValueError("Emoji context requires trusted QQ and group IDs")
    try:
        from glorybond.storage import database as zdb
        rows = zdb.load_group_chat_messages(group, limit=100, user_id=user)
    except Exception as error:
        log_message(f"EMOJI_HISTORY_READ_FALLBACK: error={type(error).__name__}", level=logging.ERROR)
        rows = []
    try:
        pending = _load_group_chat_history_redis(group)
    except Exception:
        pending = []
    merged = {str(row["message_id"]): row for row in [*pending, *rows]
              if str(row.get("user_id")) == user and row.get("message_id") is not None}
    records = sorted(merged.values(), key=lambda row: int(row.get("timestamp") or 0))
    return [row for row in records if str(row.get("text") or "").strip()
            and not str(row["text"]).lstrip().startswith(("#", "＃"))
            and not ("战力" in row["text"] and "查询" in row["text"])][-max(1, min(40, int(limit))):]


def poke_chat_context(user_id, group_id, *, as_of):
    """Recent public speech from the actual poke group, bounded by event time."""
    if group_id is None:
        return []
    user, group = str(user_id), str(group_id)
    if not all(value.isascii() and value.isdecimal() and int(value) > 0 for value in (user, group)):
        raise ValueError("Poke context requires trusted QQ and group IDs")
    boundary = int(as_of)
    group_records = load_group_chat_history(group, limit=100, time_start=boundary - 86400, time_end=boundary)
    own_records = load_group_chat_history(group, limit=40, time_start=boundary - 7 * 86400,
                                          time_end=boundary, user_id=user)
    speakers, current, earlier_group, earlier_own, seen = {}, [], [], [], set()
    for row in [*group_records, *own_records]:
        if str(row.get("group_id")) != group:
            continue
        try:
            timestamp = int(row.get("timestamp") or 0)
        except (TypeError, ValueError):
            continue
        text = str(row.get("text") or "").strip()
        author = str(row.get("user_id") or "")
        age = boundary - timestamp
        if not 0 <= age <= 7 * 86400 or not text or text.startswith(("#", "＃")):
            continue
        if not author or (age > 86400 and author != user):
            continue
        key = (str(row.get("message_id") or ""), author, timestamp, text)
        if key in seen:
            continue
        seen.add(key)
        scope = "current_group" if age <= 900 else "earlier_poker" if author == user else "earlier_group"
        speaker = speakers.setdefault(author, f"群成员{len(speakers) + 1}")
        target = current if scope == "current_group" else earlier_own if scope == "earlier_poker" else earlier_group
        target.append({"message_id": str(row.get("message_id") or ""),
                         "reply_to_message_id": row.get("reply_to_message_id"),
                         "speaker": "戳人者" if author == user else speaker,
                         "is_poking_user": author == user, "timestamp": timestamp,
                         "seconds_before_poke": age,
                         "context_scope": scope,
                         "text": text[:500], "text_truncated": len(text) > 500})
    for records in (current, earlier_group, earlier_own):
        records.sort(key=lambda row: row["timestamp"])
    return sorted([*current[-12:], *earlier_group[-8:], *earlier_own[-8:]], key=lambda row: row["timestamp"])


def recent_poke_topics(group_id, *, as_of):
    from glorybond.storage.poke_history import recent_generated
    return recent_generated(group_id, as_of=as_of)


def record_poke_topic(group_id, topic, *, as_of, source_message_ids=()):
    from glorybond.storage.poke_history import record_generated
    record_generated(group_id, topic, as_of=as_of, source_message_ids=source_message_ids)


def generate_poke_reply(*args):
    from glorybond.features.chat.prompts import generate_poke_reply as generate
    return generate(*args)


def emoji_message_state(user_id, group_id, action, message_hash, value=None):
    """Read/write regenerable emoji decisions, isolated by group and speaker."""
    user, group = str(user_id), str(group_id or "private")
    if not user.isascii() or not user.isdecimal() or (group != "private" and not group.isdecimal()):
        raise ValueError("Invalid emoji identity")
    if not re.fullmatch(r"[a-f0-9]{40}", message_hash):
        raise ValueError("Invalid emoji message hash")
    root = REDIS_KEY_EMOJI_PREFIX + group + ":" + user
    store = dmc.redis_deamon
    if action == "get":
        raw = store.hget(root + ":actions", message_hash)
        return json.loads(raw) if raw else None
    if action == "used":
        return bool(store.sismember(root + ":used", message_hash))
    with store.pipeline(transaction=True) as pipe:
        if action == "set":
            key = root + ":actions"
            pipe.hset(key, message_hash, json.dumps(value, ensure_ascii=False))
        elif action == "mark":
            key = root + ":used"
            pipe.sadd(key, message_hash)
        else:
            raise ValueError("Unknown emoji state operation")
        pipe.expire(key, 172800)
        pipe.execute()


def _redis_set_json(key, value):
    dmc.redis_deamon.set(key, json.dumps(value, ensure_ascii=False))


def _wait_official_low_priority_turn():
    """Yield background official-API work to interactive web queues."""
    from glorybond.time import current_timestamp, sleep_seconds

    while True:
        now = current_timestamp()
        active_until = getattr(dmc, "OfficialForegroundActiveUntil", 0)
        if now < active_until:
            sleep_seconds(min(active_until - now, 3))
            continue
        try:
            if dmc.redis_deamon.llen(REDIS_KEY_BATTLE_SHARE_QUEUE):
                sleep_seconds(3)
                continue
            if dmc.redis_deamon.llen(REDIS_KEY_BATTLE_ANALYZE_QUEUE):
                sleep_seconds(3)
                continue
        except Exception as error:
            log_message(f"OFFICIAL_LOW_PRIORITY_QUEUE_CHECK_ERROR: {error}")
        wait_seconds = (
            getattr(dmc, "OfficialLowPriorityLastVisitAt", 0)
            + 5
            - current_timestamp()
        )
        if wait_seconds > 0:
            sleep_seconds(wait_seconds)
            continue
        dmc.OfficialLowPriorityLastVisitAt = current_timestamp()
        return


def wzry_get_official(*args, priority="normal", **kwargs):
    """Apply business priority rules, then call the stateless API adapter."""
    from glorybond.integrations import api as zapi
    from glorybond.time import current_timestamp

    if priority == "low":
        _wait_official_low_priority_turn()
    else:
        dmc.OfficialForegroundActiveUntil = current_timestamp() + 5
    return zapi.wzry_get_official(*args, **kwargs)


def get_battle_invisible_disabled_qids():
    try:
        value = _redis_get_json(_BATTLE_INVISIBLE_DISABLED_QIDS_REDIS_KEY, default=[])
    except Exception as error:
        log_message(f"BATTLE_VISIBILITY_REDIS_READ_ERROR: {repr(error)}")
        value = []
    if not isinstance(value, list):
        value = []
    return sorted({str(item) for item in value if str(item or "").strip()})


def save_battle_invisible_disabled_qids(disabled_qids):
    disabled_qids = sorted({str(item) for item in disabled_qids if str(item or "").strip()})
    _redis_set_json(_BATTLE_INVISIBLE_DISABLED_QIDS_REDIS_KEY, disabled_qids)
    return disabled_qids


def _battle_visibility_qids(realname):
    from glorybond.features.game.battle_visibility import resolve_visibility_qids

    target_qids, missing_names = resolve_visibility_qids(
        realname,
        globals().get("sameuser", {}),
        qid,
    )
    for name in missing_names:
        log_message(f"WZRY_VISIBILITY_QID_NOT_FOUND: {name}")
    return target_qids


def sync_battle_visibility_state(realname, visible):
    from glorybond.features.game.battle_visibility import update_disabled_qids
    from glorybond.apps.qq.message_sender import BATTLE_INVISIBLE_MUTE_SECONDS
    from glorybond.apps.qq.message_sender import add_group_ban_task

    target_qids = _battle_visibility_qids(realname)
    if not target_qids:
        log_message(f"WZRY_VISIBILITY_QID_NOT_FOUND: {realname}")
        return []

    disabled_qids, changed_qids = update_disabled_qids(
        get_battle_invisible_disabled_qids(),
        target_qids,
        visible=visible,
    )
    action = "ENABLE" if visible else "DISABLE"
    for user_qid in changed_qids:
        log_message(f"WZRY_VISIBILITY_{action}_QID: {realname} {user_qid}")

    if changed_qids:
        save_battle_invisible_disabled_qids(disabled_qids)
        duration = 0 if visible else BATTLE_INVISIBLE_MUTE_SECONDS
        source = f"battle_visibility:{realname}:{'visible' if visible else 'invisible'}"
        for user_qid in target_qids:
            add_group_ban_task(user_qid, duration=duration, source=source)
    return changed_qids


def _today_hero_cached(realname, current_date, *, ignore_limit=False):
    if ignore_limit:
        return None
    raw = dmc.TodayHeroPool.get(f"{REDIS_KEY_HERO_TODAY_PREFIX}{realname}")
    if not raw:
        return None
    payload = json.loads(raw)
    if payload.get("date") != current_date:
        return None
    return payload


def _today_hero_store(realname, payload):
    current_date = payload["date"]
    dmc.TodayHeroPool.set(
        f"{REDIS_KEY_HERO_TODAY_PREFIX}{realname}",
        json.dumps(payload),
    )
    history_key = f"{REDIS_KEY_HERO_HISTORY_PREFIX}{realname}"
    history_entry = {
        "date": current_date,
        "heroname": payload.get("heroname"),
        "skinname": payload.get("skinname"),
        "selectinfo": payload.get("selectinfo"),
    }
    history_items = dmc.TodayHeroPool.lrange(history_key, 0, -1)
    for index, raw in enumerate(history_items):
        if json.loads(raw).get("date") == current_date:
            dmc.TodayHeroPool.lset(history_key, index, json.dumps(history_entry))
            return payload
    dmc.TodayHeroPool.rpush(history_key, json.dumps(history_entry))
    return payload


def _group_chat_history_key(group_id):
    return f"{_GROUP_CHAT_HISTORY_REDIS_PREFIX}{str(group_id)}"


def _record_group_chat_message_redis(record):
    """Emergency/legacy Redis writer retained until migration is verified."""
    key = _group_chat_history_key(record["group_id"])
    redis_client = dmc.redis_deamon
    redis_client.rpush(key, json.dumps(record, ensure_ascii=False))
    max_messages = int(getattr(dmc, "ChatHistoryMaxMessages", 0) or 0)
    if max_messages > 0:
        redis_client.ltrim(key, -max_messages, -1)


def _load_group_chat_history_redis(group_id):
    """Read the legacy DB0 list without trusting embedded group metadata."""
    records = []
    for raw in dmc.redis_deamon.lrange(_group_chat_history_key(group_id), 0, -1):
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            record = json.loads(raw)
        except Exception:
            continue
        if isinstance(record, dict):
            records.append({**record, "group_id": str(group_id)})
    return records


def _list_group_chat_history_groups_redis():
    groups = {}
    for key in dmc.redis_deamon.scan_iter(match=f"{_GROUP_CHAT_HISTORY_REDIS_PREFIX}*"):
        key = key.decode("utf-8") if isinstance(key, bytes) else key
        group_id = key[len(_GROUP_CHAT_HISTORY_REDIS_PREFIX):]
        if not group_id.isascii() or not group_id.isdecimal() or int(group_id) <= 0:
            continue
        count = dmc.redis_deamon.llen(key)
        if count:
            groups[group_id] = {"group_id": group_id, "message_count": count}
    return groups


def record_group_chat_message(group_id, user_id, text, *, message_id=None, reply_to_message_id=None,
                              mentions=None, plain_text=None):
    """Persist one inbound group message to PostgreSQL, with Redis fallback."""
    from glorybond.time import current_datetime_text, current_epoch_seconds

    normalized_text = str(text or "").strip()
    if not normalized_text:
        return None
    if message_id in (None, ""):
        message_id = f"{current_epoch_seconds()}:{user_id}"
    record = {
        "group_id": str(group_id),
        "user_id": str(user_id),
        "message_id": str(message_id),
        "reply_to_message_id": str(reply_to_message_id) if reply_to_message_id not in (None, "") else None,
        "time": current_datetime_text(),
        "timestamp": current_epoch_seconds(),
        "text": normalized_text,
    }
    if mentions is not None:
        record["mentions"] = [dict(item) for item in mentions]
    if plain_text is not None:
        record["plain_text"] = str(plain_text)
    try:
        from glorybond.storage import database as zdb
        zdb.upsert_group_chat_message(record, trusted_group_id=group_id)
    except Exception as error:
        log_message(
            f"GROUP_CHAT_POSTGRES_WRITE_FALLBACK: group_id={group_id} "
            f"message_id={message_id} error={type(error).__name__}",
            level=logging.ERROR,
        )
        _record_group_chat_message_redis(record)
    return record


def load_group_chat_history(group_id, limit=None, time_start=None, time_end=None, *, user_id=None):
    """Read SQL history plus any not-yet-migrated Redis records."""
    if limit is not None:
        try:
            limit = max(1, int(limit))
        except (TypeError, ValueError) as exc:
            raise ValueError("limit must be a positive integer") from exc
    try:
        legacy = _load_group_chat_history_redis(group_id)
    except Exception as error:
        log_message(
            f"GROUP_CHAT_REDIS_LEGACY_READ_SKIPPED: group_id={group_id} error={type(error).__name__}",
            level=logging.ERROR,
        )
        legacy = []
    try:
        from glorybond.storage import database as zdb
        sql_records = zdb.load_group_chat_messages(
            str(group_id), limit=limit, time_start=time_start, time_end=time_end, user_id=user_id)
    except Exception as error:
        log_message(
            f"GROUP_CHAT_POSTGRES_READ_FALLBACK: group_id={group_id} error={type(error).__name__}",
            level=logging.ERROR,
        )
        sql_records = []

    # SQL is authoritative for duplicate (group_id, message_id) records.  Redis
    # remains readable during rollout so messages written by an older process
    # between backup and deployment are not lost.
    merged = {}
    for position, record in enumerate([*legacy, *sql_records]):
        if not isinstance(record, dict):
            continue
        message_id = str(record.get("message_id") or "").strip()
        if not message_id:
            continue
        merged[message_id] = ({**record, "group_id": str(group_id)}, position)
    records = [item for item, _ in sorted(
        merged.values(),
        key=lambda pair: (int(pair[0].get("timestamp") or 0), pair[1]),
    )]
    if time_start is not None:
        records = [record for record in records if int(record.get("timestamp") or 0) >= int(time_start)]
    if time_end is not None:
        records = [record for record in records if int(record.get("timestamp") or 0) <= int(time_end)]
    if user_id is not None:
        records = [record for record in records if str(record.get("user_id")) == str(user_id)]
    if limit is not None:
        records = records[-limit:]
    return records


def list_chat_history_groups():
    """List SQL groups, including any legacy Redis-only messages during migration."""
    try:
        redis_groups = _list_group_chat_history_groups_redis()
    except Exception as error:
        log_message(f"GROUP_CHAT_REDIS_GROUPS_SKIPPED: error={type(error).__name__}", level=logging.ERROR)
        redis_groups = {}
    try:
        from glorybond.storage import database as zdb
        sql_groups = {item["group_id"]: item for item in zdb.list_group_chat_history_groups()}
    except Exception as error:
        log_message(f"GROUP_CHAT_POSTGRES_GROUPS_FALLBACK: error={type(error).__name__}", level=logging.ERROR)
        sql_groups = {}
    groups = {**redis_groups, **sql_groups}
    for group_id in redis_groups.keys() & sql_groups.keys():
        groups[group_id] = {"group_id": group_id,
                            "message_count": len(load_group_chat_history(group_id))}
    return [groups[group_id] for group_id in sorted(groups, key=int)]


from glorybond.features.game import hero_tier as _hero_tier_business


def _to_pinyin(value):
    return _hero_tier_business.to_pinyin(value)


def safe_hero_name(hero_id, default=None):
    return _hero_tier_business.safe_hero_name(hero_id, default=default)


def hero_tier_query_process():
    return _hero_tier_business.hero_tier_query_process()


def skin_votes_query_process():
    from glorybond.features.game.skin_votes import skin_votes_query_process as query

    return query()


from glorybond.features.game import battle_matchup as _battle_matchup_business


def _battle_matchup_composition(detail_list):
    return _battle_matchup_business.battle_matchup_composition(detail_list)


def hero_matchup_process(my_detail, op_detail, matchup_api=None):
    return _battle_matchup_business.hero_matchup_process(
        my_detail,
        op_detail,
        matchup_api=matchup_api,
    )


def _battle_lineup_items(detail_list):
    return _battle_matchup_business.battle_lineup_items(detail_list)


def _format_battle_lineup_ai_text(value):
    return _battle_matchup_business.format_battle_lineup_ai_text(value)


def battle_lineup_ai_process(my_lineup, op_lineup, ai_func=None):
    return _battle_matchup_business.battle_lineup_ai_process(
        my_lineup,
        op_lineup,
        ai_func=ai_func,
    )


def _compact_report_value(value, max_len=220):
    return _rankings_business.compact_report_value(value, max_len=max_len)


def _build_traversal_error(source, realname, params, error):
    return _rankings_business.build_traversal_error(
        source,
        realname,
        params,
        error,
    )


def format_traversal_error_report(title, errors):
    return _rankings_business.format_traversal_error_report(title, errors)


def peak_rank_process(player_names=None):
    return _rankings_business.peak_rank_process(player_names=player_names)


def inactivity_rank_process(player_names=None):
    return _rankings_business.inactivity_rank_process(player_names=player_names)


from glorybond.features.game import player_data as _player_data_business


def wzry_data(
    realname,
    savepath=None,
    target_userid=None,
    target_roleid=None,
    target_date=None,
    sync_battle_visibility=False,
):
    return _player_data_business.wzry_data(
        realname,
        savepath=savepath,
        target_userid=target_userid,
        target_roleid=target_roleid,
        target_date=target_date,
        sync_battle_visibility=sync_battle_visibility,
    )


def _enrich_battle_list_skills_from_cache(payload, roleid):
    return _player_data_business.enrich_battle_list_skills_from_cache(
        payload,
        roleid,
    )


def dump_specific_user(userid, roleid, target_date):
    return _player_data_business.dump_specific_user(
        userid,
        roleid,
        target_date,
    )
from glorybond.features.chat import prompts as _ai_prompts_business


def ai_parser(user_query, msg_type, network=False):
    return _ai_prompts_business.ai_parser(
        user_query,
        msg_type,
        network=network,
    )

def chat_prepare_reply(result):
    """Combine plots and publish the trace without losing a successful answer."""
    from glorybond.storage.files import combine_chat_plot_images
    from glorybond.time import monotonic_seconds

    result = dict(result)
    result["trace"] = dict(result["trace"])
    begin = monotonic_seconds()
    originals = result.get("artifacts", [])
    delivery = {"source_images": len(originals), "merged": False}
    if len(originals) > 1:
        try:
            result["artifacts"] = combine_chat_plot_images(originals)
            delivery["merged"] = True
        except Exception as error:
            delivery["error"] = type(error).__name__
            result["text"] += f"\n图表合并失败（{type(error).__name__}），以下保留原图。"
    delivery["duration_ms"] = round((monotonic_seconds() - begin) * 1000, 2)
    result["trace"]["delivery"] = delivery
    result["trace"]["duration_ms"] = result["trace"].get("duration_ms", 0) + delivery["duration_ms"]
    try:
        result["trace_url"] = chat_publish_trace(result["trace"], originals)
    except Exception as error:
        result["trace_error"] = type(error).__name__
    return result


async def agent_set_bot_avatar(image_bytes):
    from glorybond.apps.qq.profiles import set_bot_avatar
    return await set_bot_avatar(image_bytes)


async def agent_send_group_member_private_message(*, group_id, user_id, text):
    from glorybond.apps.qq.message_sender import send_group_member_private_message
    return await send_group_member_private_message(group_id=group_id, user_id=user_id, text=text)


async def agent_read_generated_image(identifier):
    from glorybond.storage.files import load_agent_artifact_image
    return await asyncio.to_thread(load_agent_artifact_image, identifier)


def agent_record_task_message(*, group_id, message_id, task_id):
    """Link an actual QQ send receipt to a task without changing its creator."""
    from glorybond.time import current_timestamp
    if (not re.fullmatch(r"[1-9][0-9]{0,19}", str(group_id))
            or not re.fullmatch(r"-?[0-9]{1,20}", str(message_id)) or int(message_id) == 0
            or not re.fullmatch(r"[a-f0-9]{32}", str(task_id))):
        raise ValueError("Invalid task message receipt")
    task = json.loads(dmc.redis_deamon.get(REDIS_KEY_AGENT_TASK_PREFIX + task_id) or "{}")
    delivery = task.get("principal", {}).get("attributes", {}).get("delivery", {})
    if (delivery.get("platform") != "qq" or delivery.get("channel") != "group"
            or str(delivery.get("recipient_id")) != str(group_id)):
        raise ValueError("Task message group does not match its bound destination")
    key = REDIS_KEY_AGENT_TASK_MESSAGE_PREFIX + str(group_id) + ":" + str(int(message_id))
    receipt = {"task_id": task_id, "group_id": str(group_id),
               "message_id": str(int(message_id)), "sent_at": current_timestamp()}
    with dmc.redis_deamon.pipeline(transaction=True) as pipe:
        pipe.set(key, json.dumps({"task_id": task_id}), ex=qq_task_message_link_ttl_seconds)
        pipe.set(REDIS_KEY_AGENT_TASK_DELIVERY_PREFIX + task_id,
                 json.dumps(receipt), ex=qq_task_message_link_ttl_seconds)
        pipe.execute()
    return True


async def agent_read_group_member_profile(*, group_id, user_id, include_avatar=True):
    """QQBot owns live member lookup and avatar retrieval; the agent receives a snapshot."""
    from glorybond.apps.qq.profiles import load_group_member_profile
    from glorybond.apps.qq.profile_data import normalize_group_member_profile
    from glorybond.integrations.api import qq_avatar_bytes

    record = await load_group_member_profile(group_id, user_id)
    profile = normalize_group_member_profile(record, group_id, user_id)
    result = {"profile": profile, "avatar_bytes": None, "avatar_error": None}
    if include_avatar:
        try:
            result["avatar_bytes"] = await asyncio.to_thread(qq_avatar_bytes, user_id, config=qq_profile_config)
        except Exception as exc:
            result["avatar_error"] = f"头像读取失败（{type(exc).__name__}），文字资料仍可用"
    return result


async def agent_recent_group_messages(group_id, count):
    import nonebot
    bot = nonebot.get_bot(str(confs["QQBot"]["bot_qid"]))
    result = await bot.get_group_msg_history(group_id=int(group_id), count=count)
    if not isinstance(result, dict) or not isinstance(result.get("messages"), list):
        raise ValueError("QQ 未返回近期群消息")
    return result["messages"][-count:]


def _player_catalog():
    from glorybond.apps.qq.agent.business_functions import build_hok_function_catalog

    visible = selected_players(userlist, "ai_chat")
    personal = selected_players(visible, "personal_report")
    return build_hok_function_catalog(
        globals(), player_keys=tuple(personal), online_keys=tuple(selected_players(visible, "online")),
        player_aliases={k: nameref.get(k, []) for k in personal},
        steam_player_keys=tuple(k for k in steam_userlist if player_enabled(k, "ai_chat")),
        policy=confs.get("QQAgent", {}).get("business_functions"))


def refresh_player_config():
    if reload_players() and dmc.qq_agent_service is not None:
        # The registered tools keep a reference to the catalog object.
        dmc.qq_agent_service.business_functions.functions = _player_catalog().functions


async def agent_runtime_start():
    """Bind QQ IO to the shared, externally maintained ReAct runtime."""
    from glorybond.agent.function_calls import assert_outside_function
    assert_outside_function()
    from glorybond.apps.qq.agent import QQAgentService
    from glorybond.storage.files import store_agent_artifact, store_automation_media
    from glorybond.agent.text import normalize_qq_text, format_chat_reply
    from glorybond.apps.qq.message_sender import add_chat_result_msg

    if dmc.qq_agent_service is not None:
        await dmc.qq_agent_service.start()
        return dmc.qq_agent_service
    config = dict(confs.get("QQAgent", {}))
    if not config.get("enabled", True):
        raise RuntimeError("QQ Agent is disabled in config.yaml")
    if config.get("log_directory", "log/glorybond.apps.qq.agent") == "log/glorybond.apps.qq.agent":
        config["log_directory"] = os.path.join(log_root, "glorybond.apps.qq.agent")
    if config.get("image_directory", "data/agent_inputs") == "data/agent_inputs":
        config["image_directory"] = os.path.join(data_root, "agent_inputs")
    if config.get("media_directory", "data/agent_media") == "data/agent_media":
        config["media_directory"] = os.path.join(data_root, "agent_media")
    config.setdefault("qq_media_roots", [os.path.join(data_root, "bili_videos")])

    async def send(packet, delivery):
        return add_chat_result_msg({**packet, "text": format_text(packet["text"])}, destination=delivery,
                                   **({"task_id": packet["task_id"]} if packet.get("task_id") else {}))

    async def prepare(packet):
        return await asyncio.to_thread(chat_prepare_reply, packet)

    async def store(identifier, raw):
        return await asyncio.to_thread(store_agent_artifact, identifier, raw)

    def format_text(text):
        names = {player: namenick.get(player) or "该玩家" for player in selected_players(userlist, "ai_chat")}
        identities = {str(identity): names[player] for mapping in (qid, userlist, roleidlist)
                      for player, identity in mapping.items() if identity and player in names}
        return format_chat_reply(normalize_qq_text(text), player_names=names,
                                 identity_names=identities, aliases=[a for key in names for a in nameref.get(key, [])])

    async def load_business_image(path, identifier):
        from glorybond.storage.files import store_business_agent_image
        return await asyncio.to_thread(store_business_agent_image, path, identifier)

    service = QQAgentService(root=project_root, config=config, admin_id=confs["QQBot"]["super_qid"],
                             bot_id=confs["QQBot"]["bot_qid"],
                             sender=send, prepare_reply=prepare, store_artifact=store, formatter=format_text,
                             member_profile_reader=agent_read_group_member_profile,
                             group_history_reader=agent_recent_group_messages,
                             bot_avatar_setter=agent_set_bot_avatar,
                             generated_image_reader=agent_read_generated_image,
                             private_message_sender=agent_send_group_member_private_message,
                             business_functions=_player_catalog(),
                             business_image_loader=load_business_image, webpage_proxy_url=clash_proxy_url,
                             automation_operation=agent_automation_operation,
                             automation_media_storer=store_automation_media,
                             chat_ignore_operation=agent_chat_ignore_operation)
    dmc.qq_agent_service = service
    try:
        await service.start()
    except BaseException:
        dmc.qq_agent_service = None
        raise
    return service


async def agent_chat(**request):
    from glorybond.agent.function_calls import assert_outside_function
    assert_outside_function()
    if await asyncio.to_thread(is_agent_chat_ignored, request.get("user_id"), request.get("group_id")):
        return {"ignored": True}
    service = await agent_runtime_start()
    return await service.chat(**request)


async def agent_clear_memory(user_id, group_id=None):
    service = await agent_runtime_start()
    return await service.clear_memory(user_id, group_id)


async def agent_task_tick():
    from glorybond.agent.function_calls import assert_outside_function
    assert_outside_function()
    if dmc.qq_agent_service is not None:
        await dmc.qq_agent_service.tick()


async def agent_runtime_stop():
    from glorybond.agent.function_calls import assert_outside_function
    assert_outside_function()
    if dmc.qq_agent_service is not None:
        await dmc.qq_agent_service.close()
        dmc.qq_agent_service = None


def agent_register_tool(**spec):
    from glorybond.agent.function_calls import assert_outside_function
    assert_outside_function()
    if dmc.qq_agent_service is None:
        raise RuntimeError("Register agent tools after runtime startup")
    dmc.qq_agent_service.runtime.registry.register(**spec)


def agent_register_function(**spec):
    """Extend the lazy business catalogue after startup, without new model tools."""
    from glorybond.agent.function_calls import assert_outside_function
    assert_outside_function()
    if dmc.qq_agent_service is None:
        raise RuntimeError("Register business functions after runtime startup")
    dmc.qq_agent_service.business_functions.register(**spec)


def chat_publish_trace(trace, artifacts=()):
    """Publish an expiring shared record and its bounded admin discovery index."""
    from glorybond.features.chat.trace import public_value, trace_index_entry
    from glorybond.storage.files import chat_plot_public_path
    from glorybond.time import current_epoch_seconds

    token = WebArtifacts.make_hash()
    payload = public_value(trace, secrets=(chat_api_config.get("api_key"), chat_readonly_dsn))
    payload["artifacts"] = [
        {"artifact_id": str(item.get("artifact_id", "")), "url": url}
        for item in artifacts if (url := chat_plot_public_path(item.get("path", "")))
    ]
    payload["expires_in_seconds"] = REDIS_TEXT_EXPIRE_SECONDS
    payload["visibility"] = "public"
    serialized = json.dumps(payload, ensure_ascii=False)
    entry = trace_index_entry(payload, token, current_epoch_seconds())
    with dmc.redis_deamon.pipeline(transaction=True) as pipe:
        pipe.set(f"{REDIS_KEY_WEB_ARTIFACT_PREFIX}{token}", serialized, ex=payload["expires_in_seconds"])
        pipe.lpush(REDIS_KEY_CHAT_TRACE_INDEX, json.dumps(entry, ensure_ascii=False))
        pipe.ltrim(REDIS_KEY_CHAT_TRACE_INDEX, 0, max(1, int(getattr(dmc, "ChatTraceMaxRecords", 1000))) - 1)
        pipe.expire(REDIS_KEY_CHAT_TRACE_INDEX, payload["expires_in_seconds"])
        saved = pipe.execute()
    if not saved or not saved[0]:
        raise RuntimeError("chat_trace_publish_failed")
    return WebArtifacts.route_url("chat_trace", token)


class WebArtifacts:
    @staticmethod
    def make_hash(seed=None):
        """Create a short stable hash from seed or a random token."""
        from glorybond.apps.web.artifacts import make_hash

        return make_hash(seed)

    @staticmethod
    def history_json_path(filename_hashed):
        """Build the public history JSON path."""
        from glorybond.storage.files import web_history_json_path

        return web_history_json_path(filename_hashed)

    @staticmethod
    def history_artifact(seed=None):
        """Create a public history JSON filename and path pair."""
        filename_hashed=WebArtifacts.make_hash(seed)
        return filename_hashed,WebArtifacts.history_json_path(filename_hashed)

    @staticmethod
    def route_url(sitetype,hash_key):
        """Build a public route URL for a stored web payload."""
        from glorybond.apps.web.artifacts import route_url

        return route_url(sitetype, hash_key, confs["WebService"]["server_domain"])

    @staticmethod
    def create_route_link(contents,sitetype):
        """Store route contents in Redis and return the public URL."""
        hash_key=WebArtifacts.make_hash()
        redis_key = f"{REDIS_KEY_WEB_ARTIFACT_PREFIX}{hash_key}"
        dmc.redis_deamon.set(redis_key,contents,ex=REDIS_TEXT_EXPIRE_SECONDS)
        return WebArtifacts.route_url(sitetype,hash_key)

    @staticmethod
    def history_route_link(filename_hashed,sitetype,caller="",time_text="",extra=None):
        """Create a route link for a history JSON artifact."""
        from glorybond.apps.web.artifacts import history_route_payload

        payload = history_route_payload(filename_hashed, caller, time_text, extra)
        return WebArtifacts.create_route_link(json.dumps(payload,ensure_ascii=False),sitetype)

    @staticmethod
    def publish_history_json_route(payload,sitetype):
        """Publish a JSON payload to the history JSON path, then return a route URL."""
        from glorybond.storage.files import write_web_history_payload

        filename_hashed = WebArtifacts.make_hash()
        write_web_history_payload(filename_hashed, payload)
        return WebArtifacts.route_url(sitetype,filename_hashed)

    @staticmethod
    def bili_video_route_link(payload):
        """Publish a Bilibili video payload to Redis and return its public detail page."""
        return WebArtifacts.create_route_link(json.dumps(payload,ensure_ascii=False),"bili_video")

from glorybond.features.game import online_status as _online_status_business


def online_process(*, with_image=False):
    return _online_status_business.online_process(with_image=with_image)


def player_status_process(realname):
    return _online_status_business.player_status_process(realname)


def camp_online_process():
    """Retain the previous Camp-based online query for explicit legacy callers."""
    return _online_status_business.online_process(use_client=False)


def player_client_online_snapshot():
    """Share one complete online snapshot and one refresh attempt per cache window."""
    from copy import deepcopy
    from math import ceil
    from glorybond.integrations.api import PlayerClientRateLimited
    from glorybond.time import monotonic_seconds

    if not player_client_config.get("enabled", False):
        raise ValueError("PlayerClient is disabled")
    ttl = max(0, float(player_client_config.get("online_cache_ttl_seconds", 60)))
    if not dmc.player_client_online_lock.acquire(timeout=float(player_client_config["rate_limit"]["max_wait_seconds"])):
        raise PlayerClientRateLimited(1, "busy")
    try:
        fingerprint = _player_client_account_fingerprint()
        cached = dmc.player_client_online_cache
        now = monotonic_seconds()
        if ttl > 0 and cached is not None and cached["fingerprint"] == fingerprint and now < cached["expires_at"]:
            if cached["snapshot"] is None:
                raise PlayerClientRateLimited(ceil(cached["expires_at"] - now), "online_cache")
            log_message("PLAYER_CLIENT_ONLINE_CACHE: hit=true")
            return deepcopy(cached["snapshot"])
        # Keep failures out of the data cache while bounding repeated refreshes.
        dmc.player_client_online_cache = None
        try:
            snapshot = player_client_query("friend_states")
            if not isinstance(snapshot, dict) or snapshot.get("complete") is not True or not isinstance(snapshot.get("players"), list):
                raise ValueError("Incomplete client friend snapshot")
        except Exception:
            dmc.player_client_online_cache = {"fingerprint": fingerprint,
                "expires_at": monotonic_seconds() + ttl, "snapshot": None}
            raise
        dmc.player_client_online_cache = {"fingerprint": fingerprint,
            "expires_at": monotonic_seconds() + ttl, "snapshot": deepcopy(snapshot)}
        return snapshot
    finally:
        dmc.player_client_online_lock.release()


from glorybond.features.game import rankings as _rankings_business


def rnk_process(rcv_msg, caller=None, show_zero=True, show_analyze=False, debug=False):
    return _rankings_business.rnk_process(
        rcv_msg,
        caller=caller,
        show_zero=show_zero,
        show_analyze=show_analyze,
        debug=debug,
    )
from glorybond.features.game import player_report as _player_report_business


def single_process(rcv_msg):
    return _player_report_business.single_process(rcv_msg)
from glorybond.features.game import battle_detail as _battle_detail_business


def view_process(rcv_msg, time_gap=analyze_time_gap):
    return _battle_detail_business.view_process(rcv_msg, time_gap=time_gap)


def btldetail_process(
    gameSvrId,
    relaySvrId,
    gameseq,
    pvptype,
    roleid,
    gen_image=False,
    show_profile=False,
    from_web=False,
    individual_show=False,
    strict_filter=True,
    archive_only=False,
):
    return _battle_detail_business.btldetail_process(
        gameSvrId,
        relaySvrId,
        gameseq,
        pvptype,
        roleid,
        gen_image=gen_image,
        show_profile=show_profile,
        from_web=from_web,
        individual_show=individual_show,
        strict_filter=strict_filter,
        archive_only=archive_only,
    )
from glorybond.features.game import hero_profiles as _hero_profiles_business


def heropower_process(realname):
    return _hero_profiles_business.heropower_process(realname)


from glorybond.features.game import hero_statistics as _hero_statistics_business
from glorybond.features.game import honor_power as _honor_power_business


def _honor_hero_from_query(query_text):
    return _honor_power_business._honor_hero_from_query(query_text)


def _honor_region_name_without_suffix(region_name):
    return _honor_power_business._honor_region_name_without_suffix(region_name)


def _honor_district_entries(district_payload):
    return _honor_power_business._honor_district_entries(district_payload)


def resolve_honor_district(region_query, district_payload=None):
    return _honor_power_business.resolve_honor_district(
        region_query, district_payload=district_payload
    )


def _honor_rank_percentile_points(rank_list):
    return _honor_power_business._honor_rank_percentile_points(rank_list)


def honor_power_query_process(realname, query_text):
    return _honor_power_business.honor_power_query_process(realname, query_text)


def single_player_single_hero_process(
    username, heroid, heroname, this_season=True
):
    return _hero_statistics_business.single_player_single_hero_process(
        username, heroid, heroname, this_season=this_season
    )


def single_player_mult_hero_process(
    username, days=30, top_n=3, min_games=2, this_season=False, *, as_report=False
):
    return _hero_statistics_business.single_player_mult_hero_process(
        username,
        days=days,
        top_n=top_n,
        min_games=min_games,
        this_season=this_season,
        as_report=as_report,
    )


def mult_player_mult_hero_process(
    days=30, top_n=5, min_games=5, this_season=False
):
    return _hero_statistics_business.mult_player_mult_hero_process(
        days=days,
        top_n=top_n,
        min_games=min_games,
        this_season=this_season,
    )


def mult_player_single_hero_process(
    hero_id, hero_name, days=30, min_games=3, top_n=5, this_season=False
):
    return _hero_statistics_business.mult_player_single_hero_process(
        hero_id,
        hero_name,
        days=days,
        min_games=min_games,
        top_n=top_n,
        this_season=this_season,
    )

from glorybond.features.game import today_hero as _today_hero_business


def todayhero_process(realname, ignore_limit=False, ai_comment=True):
    return _today_hero_business.todayhero_process(
        realname,
        ignore_limit=ignore_limit,
        ai_comment=ai_comment,
    )
def allhero_process(realname):
    return _hero_profiles_business.allhero_process(realname)
from glorybond.features.game import player_visuals as _player_visuals_business


def gradeanalyze_process(realname):
    return _player_visuals_business.gradeanalyze_process(realname)


def watchbattle_process(realname):
    return _player_visuals_business.watchbattle_process(realname)
from glorybond.features.game import battle_watch as _battle_watch_business


def watchbattleinfo_to_coplayer_res(watchbattle_json, roleid=None, game_result=None):
    return _battle_watch_business.watchbattleinfo_to_coplayer_res(
        watchbattle_json,
        roleid=roleid,
        game_result=game_result,
    )
def spoiler_process(battle_id,roleid,userid):
    return _battle_watch_business.spoiler_process(battle_id, roleid, userid)
from glorybond.features.game import battle_power as _battle_power_business

BattlePowerHistory = _battle_power_business.BattlePowerHistory


def record_battle_evaluator(record):
    redis_client = dmc.BtlAnalyzeEvaluatorPool
    redis_client.rpush(
        REDIS_KEY_BATTLE_EVALUATOR_RECORDS,
        json.dumps(record, ensure_ascii=False),
    )
    max_records = max(
        1,
        int(getattr(dmc, "BtlAnalyzeEvaluatorMaxRecords", 10000)),
    )
    redis_client.ltrim(REDIS_KEY_BATTLE_EVALUATOR_RECORDS, -max_records, -1)


def coplayer_process(
    gameSvrId,
    relaySvrId,
    gameseq,
    pvptype,
    roleid,
    spoiler_info,
    from_web=False,
    return_power_data=False,
    official_priority="normal",
    save_power_history=False,
    with_ai_analysis=False,
):
    return _battle_power_business.coplayer_process(
        gameSvrId,
        relaySvrId,
        gameseq,
        pvptype,
        roleid,
        spoiler_info,
        from_web=from_web,
        return_power_data=return_power_data,
        official_priority=official_priority,
        save_power_history=save_power_history,
        with_ai_analysis=with_ai_analysis,
    )

def mark_battle_power_failed(gameseq, reason, candidate=None):
    return _battle_power_business.mark_battle_power_failed(
        gameseq,
        reason,
        candidate,
    )


def battle_power_process(
    gameSvrId,
    relaySvrId,
    gameseq,
    pvptype,
    roleid,
    spoiler_info=None,
    from_web=False,
    official_priority="normal",
    save_power_history=True,
    gen_image=True,
    with_ai_analysis=False,
    archive_only=False,
):
    return _battle_power_business.battle_power_process(
        gameSvrId,
        relaySvrId,
        gameseq,
        pvptype,
        roleid,
        spoiler_info=spoiler_info,
        from_web=from_web,
        official_priority=official_priority,
        save_power_history=save_power_history,
        gen_image=gen_image,
        with_ai_analysis=with_ai_analysis,
        archive_only=archive_only,
    )


def evaluate_battle_power_history(game_params, roleid, official_priority="low"):
    return _battle_power_business.evaluate_battle_power_history(
        game_params,
        roleid,
        official_priority=official_priority,
    )


def find_pending_battle_power_candidate(
    days=7,
    excluded_gameseqs=None,
    start_date_str=None,
):
    return _battle_power_business.find_pending_battle_power_candidate(
        days=days,
        excluded_gameseqs=excluded_gameseqs,
        start_date_str=start_date_str,
    )


def recent_power_process(realname, days=7):
    return _battle_power_business.recent_power_process(realname, days=days)


def power_rank_process(days=7):
    return _battle_power_business.power_rank_process(days=days)

from glorybond.features.game import history_data as _history_data_business


def fetch_history(
    userid=None,
    start_date=None,
    end_date=None,
    filter_official=True,
):
    return _history_data_business.fetch_history(
        userid=userid,
        start_date=start_date,
        end_date=end_date,
        filter_official=filter_official,
    )

from glorybond.features.game import game_activity as _game_activity_business


def recentgames_process(realname):
    return _game_activity_business.recentgames_process(realname)


def collect_steam_daily_snapshots(*, on_error=None):
    from glorybond.features.game.steam_playtime import collect_daily_snapshots
    return collect_daily_snapshots(on_error=on_error)


def enqueue_battle_analyses(gameinfo, snapshot_date, *, on_error=None):
    from glorybond.features.game.battle_analysis import enqueue_daily_analyses
    return enqueue_daily_analyses(gameinfo, snapshot_date, on_error=on_error)


def collect_next_battle_analysis(*, on_error=None):
    from glorybond.features.game.battle_analysis import collect_next_analysis
    return collect_next_analysis(on_error=on_error)


def steam_playtime_process(realname, start_date, end_date, appid=None, offset=0, limit=20):
    from glorybond.features.game.steam_playtime import steam_playtime_process as impl
    return impl(realname, start_date, end_date, appid=appid, offset=offset, limit=limit)


def gametime_rank_process(days=14):
    return _game_activity_business.gametime_rank_process(days=days)

from glorybond.features.game import battle_history as _battle_history_business

Analyses = _battle_history_business.Analyses


def fetch_battle(gameseq, roleid=0):
    return _battle_history_business.fetch_battle(gameseq, roleid=roleid)

from glorybond.features.game import user_helpers as _user_helpers_business


def generate_greeting():
    return _user_helpers_business.generate_greeting()


def qid2nick(userqid):
    return _user_helpers_business.qid2nick(userqid)


def qid2realname(userqid):
    return _user_helpers_business.qid2realname(userqid)


def get_emoji(txt):
    return _user_helpers_business.get_emoji(txt)


def get_emoji_url(index):
    return _user_helpers_business.get_emoji_url(index)


def _x_subscriptions():
    return [json.loads(raw) for raw in dmc.redis_deamon.hvals(REDIS_KEY_X_SUBSCRIPTIONS)]


def _x_save_subscription(item):
    field = f"{item['user_qid']}:{item['id']}"
    return dmc.redis_deamon.hset(REDIS_KEY_X_SUBSCRIPTIONS, field, json.dumps(item, ensure_ascii=False))


def _x_delete_subscription(user_qid, account_id):
    return dmc.redis_deamon.hdel(REDIS_KEY_X_SUBSCRIPTIONS, f"{user_qid}:{account_id}")


def _x_cursor(account_id):
    raw = dmc.redis_deamon.hget(REDIS_KEY_X_CURSORS, str(account_id))
    return json.loads(raw) if raw else None


def _x_save_cursor(account_id, cursor):
    return dmc.redis_deamon.hset(REDIS_KEY_X_CURSORS, str(account_id), json.dumps(cursor))


def _x_seen(account_id, post_id):
    return bool(dmc.redis_deamon.sismember(REDIS_KEY_X_SEEN_PREFIX + str(account_id), str(post_id)))


def _x_mark_seen(account_id, post_id):
    return dmc.redis_deamon.sadd(REDIS_KEY_X_SEEN_PREFIX + str(account_id), str(post_id))


def _x_lock():
    from contextlib import contextmanager
    import uuid

    @contextmanager
    def locked():
        token = uuid.uuid4().hex
        if not dmc.redis_deamon.set(REDIS_KEY_X_PUSH_LOCK, token, nx=True, ex=int(x_subscription_config['lock_seconds'])):
            raise RuntimeError("X 订阅正在检查或更新，请稍后重试")
        try:
            yield token
        finally:
            dmc.redis_deamon.eval(
                "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end",
                1, REDIS_KEY_X_PUSH_LOCK, token,
            )
    return locked()


def _x_refresh_lock(token):
    renewed = dmc.redis_deamon.eval(
        "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('expire', KEYS[1], ARGV[2]) else return 0 end",
        1, REDIS_KEY_X_PUSH_LOCK, token, int(x_subscription_config['lock_seconds']),
    )
    if not renewed:
        raise RuntimeError("X 推送锁已失效，本次停止发送并保留游标")


def _x_render_message(bundle):
    from glorybond.features.subscriptions.x import post_text_preview
    from glorybond.rendering.gen_x_post import render_x_post_images
    from glorybond.storage.files import save_x_post_images, pil_image_from_bytes
    from glorybond.integrations.api import x_get_media_bytes
    from glorybond.time import epoch_to_text, parse_chat_time_bound, time_ago_text
    from nonebot.adapters.onebot.v11 import MessageSegment

    images = []
    reply_images = {}
    media_budget = int(x_subscription_config['max_media_images'])
    for url in bundle['post'].get('media_urls', [])[:int(x_subscription_config['max_media_images'])]:
        media_budget -= 1
        try:
            media = pil_image_from_bytes(x_get_media_bytes(url), max_pixels=int(x_subscription_config['max_media_pixels']))
            images.append(media.convert('RGB'))
        except Exception:
            bundle = dict(bundle, media_unavailable=True)
    for reply in bundle.get('replies', []):
        for url in reply.get('media_urls', [])[:max(0, media_budget)]:
            media_budget -= 1
            try:
                media = pil_image_from_bytes(x_get_media_bytes(url), max_pixels=int(x_subscription_config['max_media_pixels']))
                reply_images.setdefault(reply['id'], []).append(media.convert('RGB'))
            except Exception:
                pass
    paths = save_x_post_images(render_x_post_images(bundle, images, reply_images))
    post = bundle['post']
    name = post.get('name') or post['username']
    published = post.get('created_at')
    if published:
        timestamp = parse_chat_time_bound(published)
        stamp = epoch_to_text(timestamp, timezone_name='Asia/Shanghai') + f'（{time_ago_text(timestamp)}）'
    else:
        stamp = '时间未知'
    preview = post_text_preview(post.get('text'), x_subscription_config['message_preview_max_chars'],
                                translation=post.get('translation'))
    text = f"{name} · {stamp}\n{preview}\n"
    pictures = '\n'.join(str(MessageSegment.image(f"file://{path}")) for path in paths)
    link = f"\nhttps://x.com/{post['username']}/status/{post['id']}"
    return str(MessageSegment.text(text)) + pictures + str(MessageSegment.text(link))


def _x_send_message(message, *, metadata=None):
    from glorybond.apps.qq.message_sender import add_msg
    return add_msg(message, msg_type="group", to_id=confs["QQBot"]["group_qid"], metadata=metadata)


def x_subscribe_user(user_qid, query):
    from glorybond.features.subscriptions.x import x_subscribe_user as impl
    return impl(user_qid, query)


def x_unsubscribe_user(user_qid, query=""):
    from glorybond.features.subscriptions.x import x_unsubscribe_user as impl
    return impl(user_qid, query)


def x_my_subscription(user_qid):
    from glorybond.features.subscriptions.x import x_my_subscription as impl
    return impl(user_qid)


def x_latest_for_user(user_qid, *, on_error=None):
    from glorybond.features.subscriptions.x import x_latest_for_user as impl
    return impl(user_qid, on_error=on_error)


def x_check_and_push(*, on_error=None):
    from glorybond.features.subscriptions.x import x_check_and_push as impl
    return impl(on_error=on_error)


def x_admin_command(raw, *, on_error=None):
    from glorybond.features.subscriptions.x import x_admin_command as impl
    return impl(raw, on_error=on_error)


_BILI_VIDEO_SUBSCRIPTIONS_REDIS_KEY = "hok:bili:subscriptions"


from glorybond.features.subscriptions import bilibili as _bili_video_business


def _bili_video_normalize_subscription_item(item):
    return _bili_video_business._bili_video_normalize_subscription_item(item)


def _bili_video_normalize_subscriptions(subscriptions):
    return _bili_video_business._bili_video_normalize_subscriptions(subscriptions)


def _bili_video_get_subscriptions():
    try:
        subscriptions = _bili_video_normalize_subscriptions(
            _redis_get_json(_BILI_VIDEO_SUBSCRIPTIONS_REDIS_KEY, default={})
        )
        return subscriptions
    except Exception as error:
        log_message(f"BILI_VIDEO_SUBSCRIPTION_REDIS_READ_ERROR: {repr(error)}")
        return {}


def _bili_video_save_subscriptions(subscriptions):
    subscriptions = _bili_video_normalize_subscriptions(subscriptions)
    _redis_set_json(_BILI_VIDEO_SUBSCRIPTIONS_REDIS_KEY, subscriptions)


def _bili_video_subscription_items_for_user(subscriptions, user_qid):
    return _bili_video_business._bili_video_subscription_items_for_user(
        subscriptions, user_qid
    )


def _bili_video_set_subscription_items_for_user(subscriptions, user_qid, items):
    return _bili_video_business._bili_video_set_subscription_items_for_user(
        subscriptions, user_qid, items
    )


def _bili_video_iter_subscription_items(subscriptions):
    return _bili_video_business._bili_video_iter_subscription_items(subscriptions)


def _bili_video_identity_key(up_mid, up_name=""):
    return _bili_video_business._bili_video_identity_key(up_mid, up_name)


def _bili_video_seen_key(up_mid, up_name=""):
    return _bili_video_business._bili_video_seen_key(up_mid, up_name)


def _bili_video_seen_exists(up_mid, up_name, bvid):
    return bool(dmc.redis_deamon.sismember(_bili_video_seen_key(up_mid, up_name), str(bvid)))


def _bili_video_mark_seen(up_mid, up_name, bvids):
    clean_bvids = [str(bvid).strip() for bvid in bvids if str(bvid or "").strip()]
    if not clean_bvids:
        return 0
    return dmc.redis_deamon.sadd(_bili_video_seen_key(up_mid, up_name), *clean_bvids)


def _bili_video_seen_initialized(up_mid, up_name):
    return bool(dmc.redis_deamon.exists(_bili_video_seen_key(up_mid, up_name)))


def _bili_video_acquire_push_lock():
    from glorybond.time import current_epoch_seconds

    return bool(
        dmc.redis_deamon.set(
            "hok:lock:bili:video_push",
            str(current_epoch_seconds()),
            nx=True,
            ex=600,
        )
    )


def _bili_video_release_push_lock():
    return dmc.redis_deamon.delete("hok:lock:bili:video_push")


def _bili_video_send_group_message(message, *, metadata=None):
    from glorybond.apps.qq.message_sender import add_msg

    return add_msg(message, msg_type="group", to_id=confs["QQBot"]["group_qid"], metadata=metadata)


def bili_video_download_message(reference, *, subscription=False):
    from glorybond.integrations.api import BiliVideoError, resolve_video_reference
    from glorybond.storage.files import cached_bili_video, read_bili_video_metadata
    from glorybond.apps.qq.messages import VideoWithMetadata
    from glorybond.features.subscriptions.bilibili import format_video_metadata
    from nonebot.adapters.onebot.v11 import MessageSegment

    config = confs.get("BiliVideo", {})
    if not config.get("enabled", True):
        raise BiliVideoError("disabled")
    size = max(1, min(500, int(config.get("max_size_mb", 90))))
    timeout = max(30, min(300, int(config.get("timeout_seconds", 180))))
    height = int(config.get("max_height", 480))
    height = height if height in {480, 720} else 480
    budget = max(1, min(50, int(config.get("target_size_mb_per_5min", config.get("max_size_mb_per_5min", 10)))))
    output_size = max(1, min(100, int(config.get("max_output_size_mb", 50))))
    canonical = resolve_video_reference(reference)
    path = cached_bili_video(canonical, max_size_mb=size, timeout_seconds=timeout,
                             max_height=height, target_size_mb_per_5min=budget,
                             max_output_size_mb=output_size)
    return VideoWithMetadata(format_video_metadata(read_bili_video_metadata(path), subscription=subscription),
                             str(MessageSegment.video(path.as_uri())))


def bili_video_share_message(reference, *, scope):
    """Bind duplicate suppression to the trusted incoming conversation."""
    import hashlib
    from glorybond.integrations.api import BiliVideoError, resolve_video_reference
    from nonebot.adapters.onebot.v11 import MessageSegment
    from uuid import uuid4

    canonical = resolve_video_reference(reference)
    digest = hashlib.sha256((scope + "\n" + canonical).encode()).hexdigest()
    key = "hok:bili:share:" + digest
    token = uuid4().hex
    if not dmc.redis_deamon.set(key, token, nx=True, ex=360):
        return None
    try:
        try:
            message = bili_video_download_message(canonical)
        except BiliVideoError as error:
            if error.code != "size":
                raise
            message = str(MessageSegment.text("视频超过大小上限，请打开链接观看：\n" + canonical))
        # Preserve at least a minute of cooldown after a successful download.
        dmc.redis_deamon.eval(
            "if redis.call('get',KEYS[1]) == ARGV[1] then return redis.call('expire',KEYS[1],60) end return 0",
            1, key, token)
        return message
    except Exception:
        dmc.redis_deamon.eval(
            "if redis.call('get',KEYS[1]) == ARGV[1] then return redis.call('del',KEYS[1]) end return 0",
            1, key, token)
        raise


def _bili_video_subscribed_at_epoch(item):
    return _bili_video_business._bili_video_subscribed_at_epoch(item)


def _bili_video_subscribers_by_up():
    return _bili_video_business._bili_video_subscribers_by_up()


def _bili_video_update_subscription_identity(identity, *, up_mid=None, up_name=None):
    return _bili_video_business._bili_video_update_subscription_identity(
        identity,
        up_mid=up_mid,
        up_name=up_name,
    )


def _bili_video_format_subscriber_list(user_qids):
    return _bili_video_business._bili_video_format_subscriber_list(user_qids)


def _bili_video_format_subscription_label(item):
    return _bili_video_business._bili_video_format_subscription_label(item)


def _bili_video_find_matching_items(items, query_text):
    return _bili_video_business._bili_video_find_matching_items(items, query_text)


def _bili_video_app_url(aid):
    return _bili_video_business._bili_video_app_url(aid)


def _bili_video_mobile_url(bvid):
    return _bili_video_business._bili_video_mobile_url(bvid)


def _bili_video_pic_url(video):
    return _bili_video_business._bili_video_pic_url(video)


def _cq_escape(value):
    return _bili_video_business._cq_escape(value)


def _bili_video_pic_message_segment(video):
    return _bili_video_business._bili_video_pic_message_segment(video)


def _bili_video_page_link(up_name, video):
    return _bili_video_business._bili_video_page_link(up_name, video)


def _bili_video_format_video_message(up_name, video):
    return _bili_video_business._bili_video_format_video_message(up_name, video)


def _bili_video_format_push_message(up_name, video, subscribers):
    return _bili_video_business._bili_video_format_push_message(
        up_name, video, subscribers
    )


def _bili_video_format_latest_message(up_name, video):
    return _bili_video_business._bili_video_format_latest_message(up_name, video)


def _bili_video_similarity(query, candidate_name):
    return _bili_video_business._bili_video_similarity(query, candidate_name)


def _bili_video_resolve_best_up(query):
    return _bili_video_business._bili_video_resolve_best_up(query)


def bili_video_subscribe_user(user_qid, up_name, *, on_error=None):
    return _bili_video_business.bili_video_subscribe_user(user_qid, up_name, on_error=on_error)


def bili_video_unsubscribe_user(user_qid, query_text=""):
    return _bili_video_business.bili_video_unsubscribe_user(user_qid, query_text)


def bili_video_my_subscription(user_qid):
    return _bili_video_business.bili_video_my_subscription(user_qid)


def _bili_video_latest_for_item(item):
    return _bili_video_business._bili_video_latest_for_item(item)


def bili_video_latest_for_user(user_qid, *, on_error=None):
    return _bili_video_business.bili_video_latest_for_user(user_qid, on_error=on_error)


def bili_video_list_subscriptions():
    return _bili_video_business.bili_video_list_subscriptions()


def bili_video_check_and_push(*, debug=False, on_error=None):
    return _bili_video_business.bili_video_check_and_push(debug=debug, on_error=on_error)


def bili_video_admin_command(raw_msg, *, on_error=None):
    return _bili_video_business.bili_video_admin_command(raw_msg, on_error=on_error)


def generate_user_emoji_image(*, user_qid: str, size=None):
    from glorybond.rendering.gen_emoji_image import generate_user_emoji_image as _impl
    return _impl(user_qid=user_qid, size=size)
def extract_url_params(url):
    return _user_helpers_business.extract_url_params(url)


def get_peak_alter_list(details, processed, reverse=1):
    return _user_helpers_business.get_peak_alter_list(
        details,
        processed,
        reverse=reverse,
    )


def extract_name(from_text, precise=False):
    return _user_helpers_business.extract_name(from_text, precise=precise)
from glorybond.features.game import battle_metrics as _battle_metrics_business


def merge_crossday_gamedata(gamedata):
    return _battle_metrics_business.merge_crossday_gamedata(gamedata)


def calculate_official_battle_average(details):
    return _battle_metrics_business.calculate_official_battle_average(details)


def _battle_all_roles(battle_detail):
    return _battle_metrics_business._battle_all_roles(battle_detail)


def _find_battle_role(battle_detail, roleid=None, userid=None):
    return _battle_metrics_business._find_battle_role(
        battle_detail, roleid=roleid, userid=userid
    )


def _battle_role_has_assist_equip(role):
    return _battle_metrics_business._battle_role_has_assist_equip(role)


def calculate_battle_contribution_factor(
    battle_detail, roleid=None, userid=None, role=None
):
    return _battle_metrics_business.calculate_battle_contribution_factor(
        battle_detail,
        roleid=roleid,
        userid=userid,
        role=role,
    )


def calculate_official_battle_contribution_average(details, roleid):
    return _battle_metrics_business.calculate_official_battle_contribution_average(
        details, roleid
    )


def check_btl_official(btlname):
    return _battle_metrics_business.check_btl_official(btlname)


def check_btl_official_only_rank(btlname):
    return _battle_metrics_business.check_btl_official_only_rank(btlname)


def check_btl_official_with_matching(btlname):
    return _battle_metrics_business.check_btl_official_with_matching(btlname)


def check_btl_official_with_matching_with_entertain(btlname):
    return _battle_metrics_business.check_btl_official_with_matching_with_entertain(
        btlname
    )
def export_btldetail(gameinfo, roleid, *, client_rows=None, userid=None):
    return _player_data_business.export_battle_details(gameinfo, roleid, client_rows=client_rows, userid=userid)


def backfill_player_client_battle_details(*, start_date=None, end_date=None, apply=False):
    return _player_data_business.backfill_client_battle_details(start_date=start_date, end_date=end_date, apply=apply)

from glorybond.features import notifications as _daily_notification_business


def notify_msg_impl():
    return _daily_notification_business.notify_msg_impl()

_KPL_PUSH_LOCK_KEY = "hok:lock:kpl:push"
_KPL_PUSH_PENDING_KEY = "hok:kpl:push_pending"
_KPL_PUSHED_CIDS_KEY = "hok:kpl:pushed_cids"


from glorybond.features import kpl as _kpl_business


def _kpl_acquire_push_lock():
    from glorybond.time import current_epoch_seconds

    return bool(
        dmc.redis_deamon.set(
            _KPL_PUSH_LOCK_KEY,
            str(current_epoch_seconds()),
            nx=True,
            ex=600,
        )
    )


def _kpl_release_push_lock():
    return dmc.redis_deamon.delete(_KPL_PUSH_LOCK_KEY)


def _kpl_mark_push_pending():
    return dmc.redis_deamon.set(_KPL_PUSH_PENDING_KEY, "1", ex=3600)


def _kpl_take_push_pending():
    pending = dmc.redis_deamon.get(_KPL_PUSH_PENDING_KEY)
    if pending:
        dmc.redis_deamon.delete(_KPL_PUSH_PENDING_KEY)
        return True
    return False


def _kpl_was_pushed(cid):
    return bool(dmc.redis_deamon.sismember(_KPL_PUSHED_CIDS_KEY, str(cid)))


def _kpl_mark_pushed(cid):
    return dmc.redis_deamon.sadd(_KPL_PUSHED_CIDS_KEY, str(cid))


def _kpl_save_push_image(image_url, cid, date_text):
    from glorybond.storage.files import save_kpl_push_image

    return save_kpl_push_image(image_url, cid, date_text)


def _kpl_send_push_message(text, image_path, event=None):
    from glorybond.apps.qq.message_sender import add_text_image_msg

    return add_text_image_msg(
        text,
        image_path,
        event=event,
        msg_type="group",
        to_id=confs["QQBot"]["group_qid"],
    )


def kpl_check_and_push(
    *,
    debug: bool = False,
    event=None,
    force: bool = False,
    preview_only: bool = False,
):
    return _kpl_business.kpl_check_and_push(
        debug=debug,
        event=event,
        force=force,
        preview_only=preview_only,
    )


def kpl_match_image_generate(*, match_content: dict, size: str, resolution: str):
    return _kpl_business.kpl_match_image_generate(
        match_content=match_content,
        size=size,
        resolution=resolution,
    )


def kpl_build_match_image_prompt(*, match_content: dict):
    return _kpl_business.kpl_build_match_image_prompt(match_content=match_content)


from glorybond.features.game import history_query as _history_query_business
from glorybond.features.game import representative_battle as _representative_battle_business


def _build_representative_battle_text(best_battle, title_date):
    return _representative_battle_business._build_representative_battle_text(
        best_battle, title_date
    )


def get_daily_representative_battle(target_date=None, candidates_only=False):
    return _representative_battle_business.get_daily_representative_battle(
        target_date=target_date,
        candidates_only=candidates_only,
    )


def representative_battle_query_impl(query_text):
    return _representative_battle_business.representative_battle_query_impl(query_text)


def _build_representative_category_leader_text(category_label, candidate):
    return _representative_battle_business._build_representative_category_leader_text(
        category_label, candidate
    )


def get_representative_battle_category_leaders(target_date):
    return _representative_battle_business.get_representative_battle_category_leaders(
        target_date
    )


def representative_battle_range_debug_impl(query_text):
    return _representative_battle_business.representative_battle_range_debug_impl(
        query_text
    )


def extract_heroname(origin_text, precise=False):
    return _history_query_business.extract_heroname(origin_text, precise=precise)


def txt_contain(x, y, precise, is_origin):
    return _history_query_business.txt_contain(x, y, precise, is_origin)


def history_query_handler(rcv_msg):
    return _history_query_business.history_query_handler(rcv_msg)


def format_history_query_prefix(query_desc, stats):
    return _history_query_business.format_history_query_prefix(query_desc, stats)


def history_query_single_match(detail, realname):
    return btldetail_process(
        **detail["Params"],
        roleid=roleidlist[realname],
        gen_image=True,
        individual_show=True,
    )


def history_query_multiple_matches_link(query_target, matches):
    from glorybond.storage.files import write_web_history_payload
    from glorybond.time import current_datetime_text, current_timestamp

    now_time = current_datetime_text()
    packed_data = _history_query_business.pack_history_query_matches(
        matches,
        roleidlist,
        fetch_battle,
    )
    filename_hashed = WebArtifacts.make_hash(round(current_timestamp() * 1000000))
    write_web_history_payload(filename_hashed, packed_data)
    return WebArtifacts.history_route_link(
        filename_hashed,
        "query_select",
        query_target,
        now_time,
    )

# Atomic sliding windows and pacing are shared across workers/deployments in DB0.
from glorybond.accounts.rate import RESERVE as _PLAYER_CLIENT_RESERVE, COOLDOWN as _PLAYER_CLIENT_COOLDOWN


def player_client_rate_gate(kind):
    """Wait briefly for normal pacing; reject cooldown/quota and Redis failure."""
    import math
    import uuid
    from glorybond.integrations.api import PlayerClientRateLimited
    from glorybond import time as ztime

    rates = player_client_config["rate_limit"]
    interval = float(rates["login_interval_seconds"] if kind == "login" else rates["min_interval_seconds"])
    per_minute = int(rates["login_per_hour"] if kind == "login" else rates["per_minute"])
    per_hour = int(rates["login_per_hour"] if kind == "login" else rates["per_hour"])
    deadline = ztime.monotonic_seconds() + float(rates["max_wait_seconds"])
    while True:
        delay_ms = int((interval + random.uniform(0, float(rates["jitter_seconds"]))) * 1000)
        base = REDIS_KEY_PLAYER_CLIENT_RATE
        admitted, wait_ms, reason = dmc.redis_deamon.eval(
            _PLAYER_CLIENT_RESERVE, 3, base + ":cooldown", base + ":" + kind + ":next",
            base + ":" + kind + ":window", delay_ms, per_minute, per_hour, uuid.uuid4().hex)
        if admitted:
            return
        delay = wait_ms / 1000
        if reason == 1 or ztime.monotonic_seconds() + delay > deadline:
            raise PlayerClientRateLimited(math.ceil(delay), {1: "cooldown", 2: "interval", 3: "quota"}[reason])
        ztime.sleep_seconds(delay)


def player_client_request_error(error, *, login=False):
    """Privacy is not a risk signal; unknown rejection is never retried."""
    from glorybond.integrations.api import PlayerClientRateLimited
    from hok_research import QueryTimeout

    if isinstance(error, PlayerClientRateLimited):
        return
    # An incomplete read is not a server rejection. The query facade discards
    # its connection; the next explicit request still passes both rate gates.
    if not login and isinstance(error, QueryTimeout):
        return
    rates = player_client_config["rate_limit"]
    code = getattr(error, "code", None)
    if not login and code in rates["privacy_codes"]:
        return
    if login:
        seconds = rates["login_failure_cooldown_seconds"]
    elif code in rates["risk_codes"]:
        seconds = rates["risk_cooldown_seconds"]
    else:
        seconds = rates["error_cooldown_seconds"]
    dmc.redis_deamon.eval(_PLAYER_CLIENT_COOLDOWN, 1, REDIS_KEY_PLAYER_CLIENT_RATE + ":cooldown", int(seconds * 1000))


def _player_client_account_fingerprint():
    """Bind connection and online cache to the same current game account/route."""
    import hashlib
    from glorybond.storage.files import refresh_login_credentials

    return hashlib.sha256((refresh_login_credentials() + repr((player_client_config.get("platform_id"),
        player_client_config.get("server_id"), player_client_config.get("tree_index")))).encode()).hexdigest()


def player_client_query(operation, **parameters):
    """Reuse one connection; release the slot only after the real thread ends."""
    from glorybond.integrations import api as zapi
    from glorybond.storage import files as zfile
    from glorybond.time import monotonic_seconds

    started = monotonic_seconds()
    if not player_client_config.get("enabled", False):
        raise ValueError("PlayerClient is disabled")
    if not dmc.player_client_lock.acquire(timeout=float(player_client_config["rate_limit"]["max_wait_seconds"])):
        raise zapi.PlayerClientRateLimited(1, "busy")
    acquired = monotonic_seconds()
    try:
        fingerprint = _player_client_account_fingerprint()
        if fingerprint != dmc.player_client_session_fingerprint and dmc.player_client_adapter is not None:
            dmc.player_client_adapter.close()
            dmc.player_client_adapter = None
        dmc.player_client_session_fingerprint = fingerprint
        if dmc.player_client_adapter is None:
            dmc.player_client_adapter = zapi.PlayerClientAdapter(
                paths=zfile.player_client_state_paths(), settings=player_client_config,
                gate=player_client_rate_gate, on_error=player_client_request_error)
        return dmc.player_client_adapter.query(operation, **parameters)
    except Exception as error:
        # A rejected query retains the connection; network/auth errors discard it.
        from hok_research import QueryRejected
        if not isinstance(error, (QueryRejected, zapi.PlayerClientRateLimited)):
            if dmc.player_client_adapter is not None:
                dmc.player_client_adapter.close()
                dmc.player_client_adapter = None
        raise
    finally:
        dmc.player_client_lock.release()
        log_message(f"PLAYER_CLIENT_OPERATION_TIMING: operation={operation} "
                    f"slot_ms={round((acquired-started)*1000)} total_ms={round((monotonic_seconds()-started)*1000)}")


def hero_history_image_report(report, *, player_name="—"):
    """Render the existing history leaderboards with the same client card style."""
    from glorybond.features.game.player_client import _text
    from glorybond.rendering.gen_player_summary import render_summary
    from glorybond.storage import files as zfile

    report = {**report, "label": _text(player_name) or "—"}
    try:
        hero_ids = [row["hero_id"] for section in report["sections"] for row in section["rows"] if row["hero_id"]]
        image = render_summary(report, zfile.player_client_report_font,
                               avatar_bytes=player_client_hero_avatars(hero_ids),
                               win_rate_bands=player_client_config["win_rate_bands"])
        return {"text": "", "image_path": zfile.save_player_client_report(image)}
    except Exception as error:
        log_message(f"HERO_HISTORY_IMAGE_FAILED: error={type(error).__name__}")
        return {"text": _hero_statistics_business.hero_history_text(report), "image_path": None}


def player_client_hero_report(label, result):
    """Render one bounded hero list without issuing further game requests."""
    from glorybond.features.game.player_client import hero_report
    from glorybond.rendering.gen_player_summary import render_summary
    from glorybond.storage import files as zfile
    from glorybond.time import monotonic_seconds

    started = monotonic_seconds()
    report = hero_report(label, result, player_client_config, HeroList,
                         district_names=_player_client_title_regions())
    identity = {"player_name": report["label"], "query_label": label}
    if not report["rows"]:
        return {"text": report["text"], "image_path": None, **identity}
    avatars = player_client_hero_avatars([row["hero_id"] for row in report["rows"]])
    assets_ready = monotonic_seconds()
    try:
        image = render_summary(report, zfile.player_client_report_font, avatar_bytes=avatars,
                               win_rate_bands=player_client_config["win_rate_bands"])
        path = zfile.save_player_client_report(image)
    except Exception as error:
        log_message(f"PLAYER_CLIENT_REPORT_FAILED: error={type(error).__name__}")
        return {"text": report["text"], "image_path": None, **identity}
    log_message(f"PLAYER_CLIENT_IMAGE_TIMING: kind=heroes assets_ms={round((assets_ready-started)*1000)} "
                f"render_ms={round((monotonic_seconds()-assets_ready)*1000)}")
    return {"text": "", "image_path": path, **identity}


def _player_client_title_regions():
    """Resolve title adcodes with the existing local honor district catalog."""
    from glorybond.storage import files as zfile

    try:
        return {row["adcode"]: row["display_name"]
                for row in _honor_district_entries(zfile.read_honor_districts())}
    except Exception as error:
        log_message(f"PLAYER_CLIENT_TITLE_REGIONS_FAILED: error={type(error).__name__}")
        return {}


def player_client_hero_avatars(hero_ids):
    """Reuse the existing ID/URL avatar cache for just the displayed heroes."""
    from glorybond.integrations import api as zapi
    from glorybond.storage import files as zfile

    avatars = {}
    try:
        items = [{"heroId": str(hero_id), "avatarUrl": player_client_config["hero_avatar_url_template"].format(
            hero_id=hero_id)} for hero_id in dict.fromkeys(hero_ids)]
        avatars, missing = zfile.load_hero_tier_avatar_cache(items)
        if missing:
            downloaded = zapi.tianyuanzhiyi_hero_avatars_api(missing)
            avatars.update(downloaded)
            zfile.save_hero_tier_avatar_cache(missing, downloaded)
    except Exception as error:
        log_message(f"PLAYER_CLIENT_AVATAR_FAILED: error={type(error).__name__}")
    return avatars


def player_client_artwork(hero_ids, *, variant="illustration"):
    from glorybond.integrations import api as zapi
    from glorybond.storage import files as zfile
    template = player_client_config[{"avatar": "hero_avatar_url_template", "card": "card_artwork_url_template",
                                     "illustration": "artwork_url_template"}[variant]]
    items = [{"heroId": str(hero_id), "avatarUrl": template.format(hero_id=hero_id)}
             for hero_id in dict.fromkeys(hero_ids)]
    try:
        found, missing = zfile.player_client_artwork_cache(items)
        if missing:
            downloaded = zapi.player_client_artwork_api(missing, player_client_config)
            zfile.player_client_artwork_cache(missing, downloaded)
            found.update(downloaded)
        return found
    except Exception as error:
        log_message(f"PLAYER_CLIENT_ARTWORK_FAILED: error={type(error).__name__}")
        return {}


def player_client_screen_report(kind, label, result):
    from glorybond.features.game.player_client_profile import profile_report, statistics_report, hero_summary_report
    from glorybond.rendering.gen_player_summary import render_summary
    from glorybond.storage import files as zfile
    from glorybond.time import monotonic_seconds
    started = monotonic_seconds()
    if kind == "profile":
        report = profile_report(label, result)
    elif kind == "game":
        report = statistics_report(label, result)
    else:
        report = hero_summary_report(result, HeroList, district_names=_player_client_title_regions())
    identity = {"player_name": report["name"] if kind == "profile" else report["label"], "query_label": label}
    try:
        avatars = player_client_hero_avatars([report["hero_id"]]) if kind == "hero" else {}
        assets_ready = monotonic_seconds()
        image = render_summary(report, zfile.player_client_report_font, avatar_bytes=avatars,
                               win_rate_bands=player_client_config["win_rate_bands"])
        path = zfile.save_player_client_report(image)
        log_message(f"PLAYER_CLIENT_IMAGE_TIMING: kind={kind} assets_ms={round((assets_ready-started)*1000)} "
                    f"render_ms={round((monotonic_seconds()-assets_ready)*1000)}")
        return {"text": "", "image_path": path, **identity}
    except Exception as error:
        log_message(f"PLAYER_CLIENT_SCREEN_FAILED: kind={kind} error={type(error).__name__}")
        return {"text": report["text"], "image_path": None, **identity}


def player_client_text_report(operation, label, result, *, player=None, hero_id=None, page=1):
    """Project client protocol results into localized user-facing facts."""
    from glorybond.features.game.player_client import text_report
    from glorybond.storage import files as zfile

    skins = {}
    if operation == "displayed_skins":
        try:
            skins = zfile.player_client_skin_names()
        except Exception as error:
            log_message(f"PLAYER_CLIENT_SKIN_NAMES_FAILED: error={type(error).__name__}")
    return text_report(operation, label, result, player_client_config, HeroList,
                       player=player, hero_id=hero_id, skin_names=skins, page=page)


def player_client_close():
    with dmc.player_client_lock:
        if dmc.player_client_adapter is not None:
            dmc.player_client_adapter.close()
            dmc.player_client_adapter = None

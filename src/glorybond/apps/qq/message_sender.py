from glorybond.config.settings import REDIS_KEY_MESSAGE_OUTBOUND_QUEUE, confs
from glorybond.common import re, log_message
from glorybond import runtime as dmc
import nonebot
import asyncio
import time
import json
from nonebot.adapters.onebot.v11 import Message, MessageSegment
from nonebot.adapters.onebot.v11.exception import ActionFailed

driver = nonebot.get_driver()

MESSAGE_SEND_INTERVAL = 3
MESSAGE_CHECK_INTERVAL = 0.1
BATTLE_INVISIBLE_MUTE_SECONDS = 24 * 60 * 60


@driver.on_startup
async def _start_message_sender_loop() -> None:
    from glorybond.storage.files import read_deployed_commit

    asyncio.create_task(message_sender_loop())
    commit = await asyncio.to_thread(read_deployed_commit)
    notification = "HOK_QQBot 已启动成功"
    if commit:
        notification += (f"\nCommit: {commit['hash'][:8]}\nCommit time: {commit['committed_at']}"
                         f"\nMessage: {commit['message']}")
    else:
        notification += "\n版本信息：不可用（无法读取当前部署提交）"
    add_msg(MessageSegment.text(notification), msg_type="private", to_id=confs["QQBot"]["super_qid"])


def _stringify_message_content(content):
    if content is None:
        return ""
    if isinstance(content, Message):
        return str(content)
    if isinstance(content, MessageSegment):
        return str(Message(content))
    return str(content)


def _normalize_target_id(target):
    if target is None:
        return None
    try:
        return int(target)
    except (TypeError, ValueError):
        return target


def _resolve_destination(event=None, msg_type=None, to_id=None):
    if event is not None:
        group_id = getattr(event, "group_id", None)
        if group_id:
            return "group", group_id
        user_id = getattr(event, "user_id", None)
        if not user_id and hasattr(event, "get_user_id"):
            user_id = event.get_user_id()
        return "private", user_id
    if msg_type is None:
        msg_type = "group"
    if to_id is None:
        defaults = {
            "group": confs["QQBot"]["group_qid"],
            "private": confs["QQBot"]["super_qid"],
        }
        to_id = defaults.get(msg_type)
    return msg_type, to_id


def _enqueue_payload(payload):
    payload = _prepare_automation_payload(payload)
    return dmc.MessageQueue.lpush(REDIS_KEY_MESSAGE_OUTBOUND_QUEUE, json.dumps(payload, ensure_ascii=False))


def _prepare_automation_payload(payload):
    from uuid import uuid4
    from glorybond.agent.automation import delivery_cause
    payload = dict(payload)
    payload.setdefault("delivery_id_internal", uuid4().hex)
    metadata = {"source": "bot", **payload.get("automation_metadata", {})}
    if metadata.get("source") != "diagnostic":
        metadata.update(delivery_cause.get() or {})
    metadata.setdefault("root_id", "outbound:" + payload["delivery_id_internal"])
    metadata.setdefault("depth", 0)
    payload["automation_metadata"] = metadata
    return payload


def _automation_event(payload, kind, message_id=None):
    from glorybond.time import current_epoch_seconds
    channel, recipient = payload.get("type", "group"), str(payload["toid"])
    scope = channel + ":" + recipient
    metadata = payload.get("automation_metadata", {})
    if payload.get("kind") in {"group_forward", "private_forward"}:
        parts = []
        for node in payload.get("messages", []):
            content = node.get("data", {}).get("content", "")
            if isinstance(content, list):
                content = [MessageSegment(part["type"], part.get("data", {})) for part in content]
            parts.append(Message(content).extract_plain_text())
        text = "\n".join(parts)
    else:
        text = Message(payload.get("content", "")).extract_plain_text()
        if metadata.get("source") == "bili_video" and isinstance(metadata.get("source_text"), str):
            text = metadata["source_text"]
    return {"id": f"qq:{scope}:{message_id}" if message_id is not None else "outbound:" + payload["delivery_id_internal"],
        "kind": kind, "scope": scope, "sender_id": str(confs["QQBot"]["bot_qid"]),
        "text": text[:12000], "timestamp": current_epoch_seconds(),
        **{key: metadata[key] for key in ("source", "author_id", "author_name", "root_id", "chain", "depth", "origin_run_id") if key in metadata}}


async def _automation_before_send(payload):
    from glorybond.features.facade import automation_publish_event, automation_current_rule, automation_finish
    from glorybond.apps.qq.profiles import load_group_member_profile
    payload = _prepare_automation_payload(payload)
    if payload["automation_metadata"].get("source") == "diagnostic" or payload.get("type") != "group" or payload.get("kind") in {"group_forward", "private_forward"}:
        return payload
    jobs = await asyncio.to_thread(automation_publish_event, _automation_event(payload, "message.before_send"))
    message = Message(payload.get("content", ""))
    depth = payload["automation_metadata"].get("depth", 0)
    existing = {str(segment.data.get("qq")) for segment in message if segment.type == "at"}
    for job in jobs:
        owner = job["rule"]["owner_id"]
        try:
            profile = await load_group_member_profile(str(payload["toid"]), owner)
            if (str(profile.get("user_id")) != owner or str(profile.get("group_id")) != str(payload["toid"])
                    or not await asyncio.to_thread(automation_current_rule, job)):
                raise PermissionError("规则创建者已失去当前群成员身份或规则已取消")
        except Exception:
            await asyncio.to_thread(automation_finish, job, "cancelled")
            continue
        if owner not in existing:
            message += MessageSegment.text(" ") + MessageSegment.at(owner)
            existing.add(owner)
        payload.setdefault("automation_executions", []).append(job["id"])
        cause = payload["automation_metadata"]
        cause["chain"] = list(dict.fromkeys([*cause.get("chain", []), job["rule"]["id"]]))
        cause["depth"] = depth + 1
    payload["content"] = str(message)
    return payload


async def _automation_sent(payload, result=None, *, status=None):
    """Observe confirmed receipts; hook failures never replay or break delivery."""
    if payload.get("automation_metadata", {}).get("source") == "diagnostic":
        return
    from glorybond.features.facade import automation_publish_event, automation_finish
    identifier = _confirmed_message_id(result)
    confirmed = identifier is not None
    try:
        for execution in payload.get("automation_executions", []):
            await asyncio.to_thread(automation_finish, {"id": execution}, status or ("sent" if confirmed else "unknown"))
        if confirmed and status is None:
            await asyncio.to_thread(automation_publish_event, _automation_event(payload, "message.sent", identifier))
    except Exception as error:
        log_message(f"AUTOMATION_RECEIPT_FAILED: error_type={type(error).__name__}")


def _confirmed_message_id(result):
    value = result.get("message_id") if isinstance(result, dict) else None
    if type(value) in (str, int) and re.fullmatch(r"-?[0-9]{1,20}", str(value)) and int(value) != 0:
        return value
    return None


def add_automation_message(job, text, *, mention):
    channel = job["rule"]["scope"].split(":", 1)[0]
    message = Message()
    if mention and channel == "group":
        message += MessageSegment.at(job["rule"]["owner_id"]) + MessageSegment.text(" ")
    message += MessageSegment.text(str(text))
    return _enqueue_automation_message(job, message)


def add_automation_media(job, media):
    from glorybond.agent.automation import StoredMediaArgs
    media = StoredMediaArgs.model_validate(media.model_dump() if isinstance(media, StoredMediaArgs) else media)
    if media.kind == "face":
        message = MessageSegment.face(int(media.id))
    else:
        from glorybond.storage.files import automation_media_uri
        message = MessageSegment.image(automation_media_uri(media.id))
    return _enqueue_automation_message(job, Message(message))


def _enqueue_automation_message(job, message):
    from glorybond.features.facade import automation_enqueue_action
    channel, recipient = job["rule"]["scope"].split(":", 1)
    payload = _prepare_automation_payload({"type": channel, "toid": int(recipient), "content": str(message),
        "automation_metadata": {"source": "automation"}, "automation_executions": [job["id"]]})
    if not automation_enqueue_action(job, payload):
        raise RuntimeError("规则已取消或动作已入队，未重复发送")
    return {"queued": True}


def _format_group_ban_action(duration):
    try:
        duration = int(duration)
    except (TypeError, ValueError):
        duration = 0
    return "禁言" if duration > 0 else "解禁"


async def _handle_group_ban(bot, msg_json):
    group_id = _normalize_target_id(msg_json.get("group_id") or confs["QQBot"]["group_qid"])
    user_id = _normalize_target_id(msg_json.get("user_id"))
    try:
        duration = int(msg_json.get("duration", 0))
    except (TypeError, ValueError):
        duration = 0
    source = msg_json.get("source", "")
    action = _format_group_ban_action(duration)
    if group_id is None or user_id is None:
        add_msg(
            f"GROUP_BAN_TASK_ERROR: invalid target action={action} group_id={group_id} user_id={user_id} source={source}",
            msg_type="private",
            to_id=confs["QQBot"]["super_qid"],
        )
        return
    try:
        await bot.set_group_ban(group_id=group_id, user_id=user_id, duration=duration)
    except Exception as e:
        _report_delivery_error(e, {**msg_json, "group_id": group_id}, operation="群禁言操作")
        return


async def _handle_group_poke(bot, msg_json):
    group_id = _normalize_target_id(msg_json.get("group_id") or confs["QQBot"]["group_qid"])
    user_id = _normalize_target_id(msg_json.get("user_id"))
    source = msg_json.get("source", "")
    if group_id is None or user_id is None:
        add_msg(
            f"GROUP_POKE_TASK_ERROR: invalid target group_id={group_id} user_id={user_id} source={source}",
            msg_type="private",
            to_id=confs["QQBot"]["super_qid"],
        )
        return
    try:
        await bot.group_poke(group_id=group_id, user_id=user_id)
    except Exception as e:
        _report_delivery_error(e, {**msg_json, "group_id": group_id}, operation="群戳一戳")
        return



def _report_delivery_error(error, payload, *, operation):
    # One bounded diagnostic may be queued; diagnostics never report themselves.
    # The original send is never retried because its outcome may be unknown.
    if payload.get("automation_metadata", {}).get("source") == "diagnostic":
        return
    from glorybond.apps.qq.interval_jobs import SUBSCRIPTION_JOBS, record_outcome
    if payload.get("type", "group") == "group" and payload.get("interval_job_id") in SUBSCRIPTION_JOBS:
        record_outcome(payload["interval_job_id"], phase="delivery", error=error,
                       group_id=payload.get("toid"))
        return
    from glorybond.apps.qq.errors import report_exception
    report_exception(error, operation=operation, group_id=payload.get("toid") or payload.get("group_id"),
                     private=payload.get("type", "group") != "group")


async def _handle_forward_msg(bot, payload):
    from glorybond.features.facade import finish_forward_delivery

    if await _chat_reply_cancelled(payload):
        return
    delivery_id = payload.get("delivery_id")
    status = "sent"
    try:
        card_options = {}
        if payload.get("title"):
            card_options = {"source": payload["title"], "prompt": payload["title"]}
        if payload.get("preview"):
            card_options["news"] = [{"text": payload["preview"]}]
        target = _normalize_target_id(payload["toid"])
        if payload.get("type", "group") == "private":
            result = await bot.send_private_forward_msg(user_id=target, messages=payload["messages"], **card_options)
        else:
            result = await bot.send_group_forward_msg(group_id=target, messages=payload["messages"], **card_options)
        if _confirmed_message_id(result) is None:
            raise RuntimeError("FORWARD_RESULT: missing message_id; delivery outcome unknown")
        await _record_agent_run_receipt(bot, payload, result)
        await _automation_sent(_prepare_automation_payload(payload), result)
        await _record_task_receipt(payload, result)
        if payload.get("reply_notice") and not await _chat_reply_cancelled(payload):
            try:
                add_msg(Message(payload["reply_notice"]), msg_type="group", to_id=target,
                        task_id=payload.get("task_id"), metadata=payload.get("automation_metadata"))
            except Exception as error:
                log_message(f"CHAT_FORWARD_MENTION_FAILED: error_type={type(error).__name__}")
    except Exception as error:
        status = "failed"
        log_message(f"FORWARD_FAILED: type={payload.get('type', 'group')} target={payload.get('toid')} delivery={delivery_id} error={error!r}")
        _report_delivery_error(error, payload, operation="合并聊天记录发送")
    if delivery_id:
        try:
            finish_forward_delivery(delivery_id, status)
        except Exception as error:
            # The QQ call may already have succeeded. Never enqueue the report again here.
            log_message(f"FORWARD_STATE_FAILED: delivery={delivery_id} status={status} error={error!r}")
            _report_delivery_error(error, payload, operation="保存合并转发回执")
    if payload.get("reply_direct") and not await _chat_reply_cancelled(payload):
        try:
            direct = dict(payload["reply_direct"])
            direct["automation_metadata"] = dict(payload.get("automation_metadata", {}))
            _enqueue_payload(direct)
        except Exception as error:
            log_message(f"CHAT_BRIEF_QUEUE_FAILED: error_type={type(error).__name__}")
            _report_delivery_error(error, payload, operation="简略回复入队")


async def _send_queued_message(bot, payload, *, observe=True):
    if await _chat_reply_cancelled(payload):
        return None
    try:
        if observe:
            payload = await _automation_before_send(payload)
    except Exception as error:
        log_message(f"AUTOMATION_BEFORE_SEND_FAILED: error_type={type(error).__name__}")
    msg_type, to_id = payload.get("type"), payload.get("toid")
    message = Message(payload.get("content", ""))
    send_options = {"_timeout": 180} if any(segment.type == "video" for segment in message) else {}
    if await _chat_reply_cancelled(payload):
        return None
    try:
        if msg_type == "group":
            result = await bot.send_group_msg(group_id=_normalize_target_id(to_id), message=message, **send_options)
        elif msg_type == "private":
            result = await bot.send_private_msg(user_id=_normalize_target_id(to_id), message=message, **send_options)
        else:
            raise ValueError("Invalid queued message channel")
    except BaseException as error:
        _record_watch_lineup_outcome(payload, error=error)
        _record_watch_report_outcome(payload, error=error)
        if observe:
            await _automation_sent(payload, status="failed" if isinstance(error, ActionFailed) else "unknown")
        raise
    _record_watch_lineup_outcome(payload, result=result)
    _record_watch_report_outcome(payload, result=result)
    await _record_poke_battle_receipt(bot, payload, result)
    await _record_agent_run_receipt(bot, payload, result)
    if observe:
        await _automation_sent(payload, result)
        await _record_task_receipt(payload, result)
    return result


async def _record_poke_battle_receipt(bot, payload, result):
    if not payload.get("poke_battle") or _confirmed_message_id(result) is None:
        return
    from glorybond.storage.poke_battles import record_sent

    try:
        await asyncio.to_thread(record_sent, bot.self_id, payload["type"], payload["toid"],
                                payload["poke_battle"], _confirmed_message_id(result))
    except Exception as error:
        # The report was already delivered: diagnose the state write, never resend.
        log_message("POKE_BATTLE_RECEIPT_FAILED: error_type=" + type(error).__name__)
        _report_delivery_error(error, payload, operation="登记戳一戳待分析战绩")


def _record_watch_lineup_outcome(payload, *, result=None, error=None):
    if not payload.get("watch_lineup_key"):
        return
    from glorybond.storage.watch_lineups import record_outcome

    status = "failed" if isinstance(error, ActionFailed) else "unknown"
    if error is None and _confirmed_message_id(result) is not None:
        status = "sent"
    try:
        record_outcome(payload, status)
    except Exception as exc:
        log_message("WATCH_LINEUP_RECEIPT_FAILED: error_type=" + type(exc).__name__)


def _record_watch_report_outcome(payload, *, result=None, error=None):
    if not payload.get("watch_report_key"):
        return
    from glorybond.storage.watch_reports import record_outcome

    status = "failed" if isinstance(error, ActionFailed) else "unknown"
    if error is None and _confirmed_message_id(result) is not None:
        status = "sent"
    try:
        record_outcome(payload, status)
    except Exception as exc:
        log_message("WATCH_REPORT_RECEIPT_FAILED: error_type=" + type(exc).__name__)


async def _send_video_with_metadata(bot, payload):
    # Both parts are reserved in one queue item, so other queued messages cannot
    # interleave. Only the video receipt publishes the subscription event.
    caption = {**payload, "content": payload["caption"]}
    result = await _send_queued_message(bot, caption, observe=False)
    if _confirmed_message_id(result) is None:
        raise RuntimeError("视频说明发送结果未确认，未继续发送视频。")
    return await _send_queued_message(bot, payload)


async def _chat_reply_cancelled(payload):
    from glorybond.storage.chat_cancellations import normalize_key, was_recalled
    key = normalize_key(payload.get("automation_metadata", {}).get("chat_message_key"))
    if key is None:
        return False
    from glorybond.apps.qq.handlers.chat import live_chat_rollouts
    if live_chat_rollouts.was_recalled(key):
        return True
    try:
        persisted = await asyncio.to_thread(was_recalled, key)
    except Exception as exc:
        # Do not send a guarded reply whose withdrawal status cannot be checked.
        log_message(f"CHAT_REPLY_WITHDRAWAL_CHECK_FAILED: error={type(exc).__name__}")
        return True
    return persisted or live_chat_rollouts.was_recalled(key)


async def _record_agent_run_receipt(bot, payload, result):
    metadata = payload.get("automation_metadata", {})
    message_id = _confirmed_message_id(result)
    if not message_id or not metadata.get("origin_run_id") or not metadata.get("origin_session_id"):
        return
    try:
        from glorybond.storage.agent_run_receipts import record_receipt
        await asyncio.to_thread(record_receipt, bot_id=bot.self_id, channel=payload["type"],
            recipient_id=payload["toid"], message_id=message_id,
            run_id=metadata["origin_run_id"], session_id=metadata["origin_session_id"])
    except Exception as exc:
        # A receipt-index failure must never resend an already delivered reply.
        log_message(f"AGENT_RUN_RECEIPT_SAVE_FAILED: error={type(exc).__name__}")


async def _record_task_receipt(payload, result):
    if payload.get("type", "group") != "group" or not payload.get("task_id"):
        return
    try:
        from glorybond.features.facade import agent_record_task_message
        saved = await asyncio.to_thread(agent_record_task_message, group_id=payload["toid"],
            message_id=result.get("message_id") if isinstance(result, dict) else None, task_id=payload["task_id"])
        if not saved:
            raise RuntimeError("Task receipt association was not saved")
    except Exception as exc:
        log_message(f"TASK_MESSAGE_RECEIPT_SAVE_FAILED: task_id={payload['task_id']} error={type(exc).__name__}")
        _report_delivery_error(exc, payload, operation="保存任务发送回执")


def _bind_task_id(payload, task_id):
    if task_id is not None and payload["type"] == "group":
        if not isinstance(task_id, str) or not re.fullmatch(r"[a-f0-9]{32}", task_id):
            raise ValueError("Invalid trusted task ID")
        payload["task_id"] = task_id
    return payload


async def message_sender_loop():
    while True:
        last_ts = getattr(dmc, "last_msg_send_ts", 0)
        if time.time() - last_ts < MESSAGE_SEND_INTERVAL:
            await asyncio.sleep(MESSAGE_CHECK_INTERVAL)
            continue
        try:
            result = dmc.MessageQueue.rpop(REDIS_KEY_MESSAGE_OUTBOUND_QUEUE)
        except Exception as error:
            from glorybond.apps.qq.errors import report_exception
            report_exception(error, operation="读取消息队列")
            await asyncio.sleep(max(1, MESSAGE_CHECK_INTERVAL))
            continue
        if not result:
            await asyncio.sleep(MESSAGE_CHECK_INTERVAL)
            continue
        try:
            from glorybond.storage.files import refresh_login_credentials
            refresh_login_credentials()
            bot = nonebot.get_bot(confs["QQBot"]["bot_qid"])
        except KeyError:
            await asyncio.sleep(MESSAGE_CHECK_INTERVAL)
            dmc.MessageQueue.rpush(REDIS_KEY_MESSAGE_OUTBOUND_QUEUE, result)
            continue
        msg_json = None
        receipt = None
        try:
            msg_json = json.loads(result)
            if msg_json.get("kind") == "group_ban":
                await _handle_group_ban(bot, msg_json)
            elif msg_json.get("kind") == "group_poke":
                await _handle_group_poke(bot, msg_json)
            elif msg_json.get("kind") in {"group_forward", "private_forward"}:
                await _handle_forward_msg(bot, msg_json)
            elif msg_json.get("kind") == "video_with_metadata":
                receipt = await _send_video_with_metadata(bot, msg_json)
            else:
                receipt = await _send_queued_message(bot, msg_json)
        except Exception as exc:
            # A timeout can follow a successful QQ send. Never replay the action.
            log_message(f"MESSAGE_SEND_FAILED: error={type(exc).__name__}; delivery unconfirmed; not retried")
            if isinstance(msg_json, dict):
                _report_delivery_error(exc, msg_json, operation="QQ 消息发送")
        else:
            if isinstance(msg_json, dict) and msg_json.get("interval_job_id"):
                from glorybond.apps.qq.interval_jobs import record_outcome
                error = None if _confirmed_message_id(receipt) is not None else RuntimeError("QQ投递未返回有效消息回执")
                record_outcome(msg_json["interval_job_id"], phase="delivery", error=error,
                               group_id=msg_json.get("toid"))
        finally:
            dmc.last_msg_send_ts = time.time()



def add_msg(content, *, event=None, msg_type=None, to_id=None, task_id=None, metadata=None, poke_battle=None):
    return _enqueue_payload(_message_payload(content, event=event, msg_type=msg_type, to_id=to_id,
                                             task_id=task_id, metadata=metadata, poke_battle=poke_battle))


def _message_payload(content, *, event=None, msg_type=None, to_id=None, task_id=None, metadata=None, poke_battle=None):
    from glorybond.apps.qq.messages import VideoWithMetadata
    from glorybond.apps.qq.interval_jobs import current_interval_job
    resolved_type, resolved_id = _resolve_destination(event=event, msg_type=msg_type, to_id=to_id)
    resolved_id = _normalize_target_id(resolved_id)
    if resolved_type not in {"group", "private"} or resolved_id is None:
        raise ValueError("Invalid message target")
    payload = {
        "type": resolved_type,
        "toid": resolved_id,
        "content": _stringify_message_content(content.video if isinstance(content, VideoWithMetadata) else content),
    }
    if isinstance(content, VideoWithMetadata):
        payload.update(kind="video_with_metadata", caption=str(MessageSegment.text(content.text)))
    if metadata:
        payload["automation_metadata"] = dict(metadata)
    if poke_battle is not None:
        from glorybond.storage.poke_battles import normalize_reference
        payload["poke_battle"] = normalize_reference(poke_battle)
    if resolved_type == "group" and current_interval_job.get() and (metadata or {}).get("source") != "diagnostic":
        payload["interval_job_id"] = current_interval_job.get()
    return _bind_task_id(payload, task_id)


class PrivateMessageOutcomeUnknown(RuntimeError):
    """A submitted private send must not be replayed without a receipt."""

    def __init__(self, message):
        super().__init__(message)
        self.error_details = {"phase": "qq_private_send", "error_type": type(self).__name__,
                              "outcome_unknown": True, "retryable": False}


async def send_group_member_private_message(*, group_id, user_id, text):
    """Send literal private text and await QQ's receipt through the common outlet."""
    from glorybond.apps.qq.profiles import load_group_member_profile

    group, user = str(group_id), str(user_id)
    if any(type(value) not in (str, int) or not str(value).isascii() or not str(value).isdecimal()
           or not 0 < int(value) < 10 ** 20 for value in (group_id, user_id)):
        raise ValueError("私发消息的群号和QQ无效")
    limits = confs.get("QQAgent", {}).get("private_messages", {})
    if not limits.get("enabled", True):
        raise PermissionError("群成员私发功能已关闭")
    if not isinstance(text, str) or not text.strip() or "\x00" in text or len(text) > int(limits.get("max_chars", 4000)):
        raise ValueError("私发正文为空、无效或超过配置上限")
    bot_id = str(confs["QQBot"]["bot_qid"])
    if user == bot_id:
        raise ValueError("不能私发给机器人自身")
    bot = nonebot.get_bot(bot_id)
    if str(bot.self_id) != bot_id:
        raise ValueError("私发账号与配置机器人不一致")
    # Recheck at the send boundary; group_id supplies NapCat's temporary-session context.
    member = await load_group_member_profile(group, user)
    if str(member.get("group_id")) != group or str(member.get("user_id")) != user:
        raise ValueError("未确认私发对象的群成员身份")
    try:
        result = await bot.send_private_msg(user_id=int(user), group_id=int(group),
            message=Message(MessageSegment.text(text)), auto_escape=True)
    except ActionFailed:
        raise
    except asyncio.CancelledError:
        raise
    except Exception as error:
        raise PrivateMessageOutcomeUnknown("QQ私发响应丢失，结果未知，禁止自动重发") from error
    message_id = result.get("message_id") if isinstance(result, dict) else None
    try:
        receipt = int(message_id) if type(message_id) in (str, int) else 0
    except ValueError:
        receipt = 0
    if not receipt:
        raise PrivateMessageOutcomeUnknown("QQ未返回有效私发消息ID，结果未知，禁止自动重发")
    await _automation_sent(_prepare_automation_payload({"type": "private", "toid": int(user),
        "content": str(Message(MessageSegment.text(text))), "automation_metadata": {"source": "agent"}}), result)
    return {"message_id": str(receipt)}


def _forward_node(content, sender_name, *, sender_id=None):
    return {"type": "node", "data": {
        "name": str(sender_name), "uin": str(confs["QQBot"]["bot_qid"] if sender_id is None else sender_id), "content": content,
    }}


def _forward_nodes(text_nodes, sender_name):
    if not text_nodes or any(not isinstance(text, str) or not text.strip() for text in text_nodes):
        raise ValueError("Forward requires non-empty text nodes")
    return [_forward_node([{"type": "text", "data": {"text": text}}], sender_name) for text in text_nodes]


def _forward_card_fields(title, preview):
    fields = {}
    for key, value in (("title", title), ("preview", preview)):
        if value is not None:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Forward {key} must be non-empty text")
            fields[key] = value.strip()
    return fields


def add_forward_msg(text_nodes, *, event, sender_name="机器人", title=None, preview=None, metadata=None):
    """Queue native chat records back to the command's group or private sender."""
    msg_type, target = _resolve_destination(event=event)
    target = _normalize_target_id(target)
    if msg_type == "group":
        return add_group_forward_msg(text_nodes, group_qid=target, sender_name=sender_name, title=title, preview=preview, metadata=metadata)
    if msg_type != "private" or type(target) is not int or target <= 0:
        raise ValueError("Invalid private forward target")
    payload = {"kind": "private_forward", "type": "private", "toid": target,
               "messages": _forward_nodes(text_nodes, sender_name)}
    payload.update(_forward_card_fields(title, preview))
    if metadata:
        payload["automation_metadata"] = dict(metadata)
    return _enqueue_payload(payload)


def add_group_forward_msg(text_nodes, *, group_qid=None, sender_name="机器人", title=None, preview=None, delivery_id=None, delivery_ttl=604800, metadata=None):
    """Queue one native merged-forward message; external content stays literal text."""
    group_id = _normalize_target_id(group_qid or confs["QQBot"]["group_qid"])
    if type(group_id) is not int or group_id <= 0:
        raise ValueError("Invalid group forward target")
    messages = _forward_nodes(text_nodes, sender_name)
    payload = {"kind": "group_forward", "type": "group", "toid": group_id, "messages": messages}
    payload.update(_forward_card_fields(title, preview))
    if metadata:
        payload["automation_metadata"] = dict(metadata)
    if delivery_id:
        from glorybond.features.facade import enqueue_forward_message
        payload["delivery_id"] = delivery_id
        return enqueue_forward_message(payload, delivery_id=delivery_id, ttl=delivery_ttl)
    return _enqueue_payload(payload)


def add_text_image_msg(text, image_path, *, event=None, msg_type=None, to_id=None):
    message = MessageSegment.text(str(text)) + MessageSegment.image(
        f"file:///{image_path}"
    )
    return add_msg(message, event=event, msg_type=msg_type, to_id=to_id)


def _watch_lineup_key(battle_id, event):
    from glorybond.storage.watch_lineups import lineup_key

    channel, recipient = _resolve_destination(event=event)
    return lineup_key(bot_id=confs["QQBot"]["bot_qid"], channel=channel,
                      recipient=recipient, battle_id=battle_id)


def watch_lineup_queued(battle_id, *, event):
    from glorybond.storage.watch_lineups import already_queued

    return already_queued(_watch_lineup_key(battle_id, event))


def add_watch_lineup_msg(battle_id, image_path, *, event):
    """Atomically enqueue the first lineup before its later screenshot."""
    from glorybond.storage.watch_lineups import enqueue_once

    key = _watch_lineup_key(battle_id, event)
    content = MessageSegment.text("本局双方阵容") + MessageSegment.image(f"file:///{image_path}")
    payload = _prepare_automation_payload(_message_payload(content, event=event,
                                                          metadata={"source": "watch_lineup"}))
    payload["watch_lineup_key"] = key
    return enqueue_once(key, payload)


def battle_reply_message(battle):
    """The same single-battle text/link/image used by manual and watch reports."""
    return MessageSegment.text(battle["text"]) + MessageSegment.image(battle["image_path"])


def offer_watch_report(scope, target, reference, *, event):
    from glorybond.storage.watch_reports import offer
    from glorybond.time import current_timestamp

    instruction = ("本群成员均可在2分钟内回复“是”或“否”，以首个有效回答为准。" if scope[1] == "group"
                   else "请在2分钟内回复“是”或“否”。")
    content = MessageSegment.text(
        f"观战的【{target['display_name']}】本局结束后，要推送该局战绩吗？\n{instruction}")
    if scope[1] == "group":
        content = MessageSegment.at(scope[3]) + content
    payload = _prepare_automation_payload(_message_payload(content, event=event,
                                                          metadata={"source": "watch_report_prompt"}))
    return offer(scope, target, reference, payload, now=current_timestamp())


def add_watch_report_msg(job, battle):
    from glorybond.storage.watch_reports import finish

    payload = _prepare_automation_payload(_message_payload(battle_reply_message(battle),
        msg_type=job["scope"][1], to_id=job["scope"][2], metadata={"source": "watch_report"},
        poke_battle=battle.get("poke_battle")))
    payload["watch_report_key"] = job["key"]
    return finish(job, payload=payload)


def add_chat_result_msg(result, *, event=None, destination=None, task_id=None):
    """Queue detailed records followed by the existing brief reply for AI finals."""
    mention_id = None
    if destination is not None:
        if destination.get("platform") != "qq" or destination.get("channel") not in {"group", "private"}:
            raise ValueError("Invalid trusted QQ destination")
        if destination["channel"] == "group":
            mention_id = destination.get("mention_user_id")
    elif event is not None and getattr(event, "group_id", None):
        mention_id = getattr(event, "user_id", None)
        if mention_id is None and hasattr(event, "get_user_id"):
            mention_id = event.get_user_id()
    message = Message()
    if mention_id is not None:
        if isinstance(mention_id, bool) or not isinstance(mention_id, (str, int)):
            raise ValueError("Invalid trusted QQ mention target")
        if mention_id != "all":
            mention_id = _normalize_target_id(mention_id)
            if type(mention_id) is not int or mention_id <= 0:
                raise ValueError("Invalid trusted QQ mention target")
    variants = result.get("variants", {})
    dual = all(isinstance(variants.get(key), str) and variants[key].strip() for key in ("chat", "detailed"))
    if not dual and result.get("delivery_variant") == "detailed":
        return _add_chat_forward_result(result, event=event, destination=destination,
                                        task_id=task_id, mention_id=mention_id)
    if mention_id is not None:
        message += MessageSegment.at(str(mention_id)) + MessageSegment.text(" ")
    message += MessageSegment.text(variants["chat"] if dual else str(result["text"]))
    for artifact in result.get("artifacts", []):
        message += MessageSegment.image(artifact["path"])
    if confs.get("QQAgent", {}).get("show_trace_link", False):
        if result.get("trace_url"):
            message += MessageSegment.text("\n\n运行记录：" + result["trace_url"])
        elif result.get("trace_error"):
            message += MessageSegment.text("\n\n运行记录链接暂不可用（" + result["trace_error"] + "）")
    if destination is not None:
        payload = _message_payload(message, msg_type=destination["channel"], to_id=destination["recipient_id"],
                                   task_id=task_id, metadata=result.get("_automation_metadata"))
    else:
        payload = _message_payload(message, event=event, task_id=task_id, metadata=result.get("_automation_metadata"))
    if dual:
        forward = _chat_forward_payload({**result, "text": variants["detailed"]}, event=event, destination=destination,
                                        task_id=task_id, mention_id=None)
        forward["reply_direct"] = payload
        return _enqueue_payload(forward)
    return _enqueue_payload(payload)


def _add_chat_forward_result(result, *, event, destination, task_id, mention_id):
    return _enqueue_payload(_chat_forward_payload(result, event=event, destination=destination,
                                                  task_id=task_id, mention_id=mention_id))


def _chat_forward_payload(result, *, event, destination, task_id, mention_id):
    from glorybond.agent.text import split_chat_forward_text
    if destination is not None:
        channel, target = destination["channel"], destination["recipient_id"]
    else:
        channel, target = _resolve_destination(event=event)
    target = _normalize_target_id(target)
    if channel not in {"group", "private"} or type(target) is not int or target <= 0:
        raise ValueError("Invalid trusted chat forward destination")
    policy = confs.get("QQAgent", {}).get("reply_forward", {})
    limit = max(500, min(4000, int(policy.get("node_max_chars", 2500))))
    sender = policy.get("sender_name", "机器人")
    messages = []
    question = result.get("_reply_question")
    if isinstance(question, dict) and isinstance(question.get("text"), str):
        user_id = question.get("user_id")
        if type(user_id) in (str, int) and re.fullmatch(r"[1-9][0-9]{0,19}", str(user_id)):
            question_sender, question_id = question.get("name") or "用户原话", user_id
        else:
            question_sender, question_id = "提问内容", None
        messages.append(_forward_node([{"type": "text", "data": {"text": question["text"] or "（本次消息无文字）"}}],
                                      question_sender, sender_id=question_id))
    elif isinstance(result.get("trace", {}).get("question"), str) and result["trace"]["question"]:
        messages.extend(_forward_nodes([result["trace"]["question"]], "提问内容"))
    messages.extend(_forward_node([{"type": "text", "data": {"text": text}}], sender)
                    for text in split_chat_forward_text(result["text"], limit))
    for artifact in result.get("artifacts", []):
        segment = MessageSegment.image(artifact["path"])
        messages.append(_forward_node([{"type": segment.type, "data": segment.data}], sender))
    if policy.get("show_trace_link", True):
        if result.get("trace_url"):
            messages.extend(_forward_nodes(["思考轨迹：" + result["trace_url"]], sender))
        elif result.get("trace_error"):
            messages.extend(_forward_nodes(["思考轨迹链接生成失败"], sender))
    payload = _bind_task_id({"kind": channel + "_forward", "type": channel, "toid": target,
        "messages": messages, "automation_metadata": result.get("_automation_metadata", {})}, task_id)
    payload.update(_forward_card_fields(policy.get("title", "详细回复"), None))
    if channel == "group" and mention_id is not None:
        payload["reply_notice"] = str(MessageSegment.at(str(mention_id)) +
            MessageSegment.text(" " + policy.get("mention_text", "详细回复见聊天记录。")))
    return payload


def add_group_ban_task(user_qid, *, duration=BATTLE_INVISIBLE_MUTE_SECONDS, group_qid=None, source=""):
    payload = {
        "kind": "group_ban",
        "group_id": _normalize_target_id(group_qid or confs["QQBot"]["group_qid"]),
        "user_id": _normalize_target_id(user_qid),
        "duration": int(duration),
        "source": str(source),
    }
    return _enqueue_payload(payload)


def add_group_poke_task(user_qid, *, group_qid=None, source=""):
    payload = {
        "kind": "group_poke",
        "group_id": _normalize_target_id(group_qid or confs["QQBot"]["group_qid"]),
        "user_id": _normalize_target_id(user_qid),
        "source": str(source),
    }
    return _enqueue_payload(payload)

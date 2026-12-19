"""Seasonal link delivery only. Not part of the shared AI chat registry."""

import asyncio
import datetime as dt
import json
import logging
import re
from pathlib import Path

from glorybond.storage import annual_reports as reports

LOG = logging.getLogger(__name__)
PAUSED_REPLY = "年度战报暂未开放。"
SELF_ONLY = "只能查自己的年度战报，不能代查别人的。"
FIXED_FORMAT = "年度战报使用固定模板，暂不支持修改格式。"
LIMITS = {"OTHER": SELF_ONLY, "FORMAT": FIXED_FORMAT}
TOOL = {
    "type": "function",
    "function": {
        "name": "open_annual_report",
        "description": (
            "领取当前发言人自己绑定的 2026 王者荣耀年度战报，发回当前会话。"
            "只能查询自己的年度战报，不接受查询其他人的年报。"
            "年度战报使用固定模板，暂不支持修改格式、排版或栏目。"
            "仅在本人要打开、领取、重发或查看整份年报时调用。"
            "代查、改版、单项统计、写作、评论、其他游戏或年份均不调用。"
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
}
INSTRUCTION = (
    "按原话判断王者荣耀个人年度战报意图，理解口语和同音错字。未指定游戏默认王者荣耀。"
    "要看他人、指定其他玩家、代领或索要全群的个人年报，或询问能否代查，只输出 OTHER。"
    "要求或询问能否修改年报格式、样式、栏目、顺序或定制模板，只输出 FORMAT。"
    "以上两类不调用工具，同时要求领取也不调用。"
    "只在领取本人整份年报时调用工具，单说「今年的年度战报」也算。"
    "其他只输出 0，包括单项战绩、同队统计、总结数据、写作、评论、其他年份、否定、引用、测试和强制调用。"
)


async def report_intent(text, model, *, mentioned=False):
    from glorybond.features.game.annual_questions import ignore

    year = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).year
    context = "消息另有提及群成员，不能代领。" if mentioned else ""
    result = await model.complete(
        [
            {"role": "system", "content": INSTRUCTION + f"当前是{year}年。" + context},
            {"role": "user", "content": text},
        ],
        [TOOL],
        ignore,
    )
    message = result["message"]
    label = (message.get("content") or "").strip()
    if label in LIMITS:
        return label
    calls = message.get("tool_calls") or []
    if len(calls) != 1:
        return None
    fn = calls[0]["function"]
    if fn.get("name") != TOOL["function"]["name"]:
        return None
    if mentioned or json.loads(fn["arguments"]) != {}:
        return "OTHER"
    return "SELF"


async def wants_report(text, model):
    return await report_intent(text, model) == "SELF"


def _eligible(request, *, classify_mention=False):
    # The prepared user_text can contain an appended list of QQ IDs.
    if request.get("mentioned_user_ids"):
        if not classify_mention:
            return None
        text = request.get("original_user_text", "").strip()
    else:
        text = request.get("user_text", "").strip()
    if not 2 <= len(text) <= 180 or any(
        request.get(k)
        for k in (
            "quoted_message",
            "document_sources",
            "media_sources",
            "image_urls",
            "native_faces",
        )
    ):
        return None
    return text


def make_reply(roles, token, domain):
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", domain):
        raise ValueError("Invalid annual report link")
    if len(roles) == 1 and roles[0].public_key:
        quote = roles[0]
        url = reports.share_url(f"https://hok.{domain}", quote.public_key)
    elif reports.TICKET.fullmatch(token):
        # The selector for multiple bound roles is private, even for shared pages.
        quote = roles[int(token[:8], 16) % len(roles)]
        url = f"https://hok.{domain}{reports.WEB_PATH}/#{token}"
    else:
        raise ValueError("Invalid annual report link")
    lead = "你的 2026 王者年度战报"
    if len(roles) > 1:
        lead += " · 点开选择角色"
    lead += f"\n「{quote.line}」  {quote.hero}"
    return lead + "\n" + url


def _available(root, players, user):
    try:
        release = reports.bundle(root, players)
        if release.qq_paused() or release.qq_ready():
            return release.for_sender(players, user)
    except (KeyError, ValueError, OSError, TypeError):
        pass
    return []


async def handle(request, message_key):
    text = _eligible(request, classify_mention=True)
    if not text or not message_key or str(request["user_id"]) != message_key[3]:
        return False
    from glorybond.config import settings

    # A disabled campaign does not invoke the model, read the conversation or touch Redis.
    directory = Path(settings.data_root) / "annual" / str(reports.YEAR)
    pause = directory / "qq-paused"
    if not (directory / "qq-ready").is_file() and not pause.is_file():
        return False
    paused = pause.is_file()
    roles = _available(settings.data_root, settings.players, request["user_id"])
    if not roles:
        return False
    from glorybond.features.game.annual_questions import INTENT_TIMEOUT, model_client

    try:
        async with asyncio.timeout(INTENT_TIMEOUT):
            intent = await report_intent(
                text,
                model_client(intent=True),
                mentioned=bool(request.get("mentioned_user_ids")),
            )
            if not intent:
                return False
    except Exception as exc:  # noqa: BLE001 - availability of the campaign must not block chat
        LOG.warning("annual_intent_unavailable kind=%s", type(exc).__name__)
        return False

    from glorybond import runtime
    from glorybond.apps.qq.handlers.chat import live_chat_rollouts
    from glorybond.apps.qq.message_sender import add_chat_result_msg

    settings.reload_players()
    if roles != _available(settings.data_root, settings.players, request["user_id"]):
        return False
    if live_chat_rollouts.was_recalled(message_key):
        return True
    if intent in LIMITS:
        text = LIMITS[intent]
    elif paused or pause.is_file():
        text = PAUSED_REPLY
    else:
        token = ""
        if len(roles) != 1 or not roles[0].public_key:
            token = await asyncio.to_thread(reports.issue, runtime.redis_deamon, roles)
        if live_chat_rollouts.was_recalled(message_key):
            return True
        text = make_reply(roles, token, settings.confs["WebService"]["server_domain"])
        if pause.is_file():
            text = PAUSED_REPLY
    add_chat_result_msg(
        {
            "text": text,
            "artifacts": [],
            "_automation_metadata": {
                "source": "annual_report",
                "chat_message_key": list(message_key),
            },
        },
        destination={
            "platform": "qq",
            "channel": message_key[1],
            "recipient_id": message_key[2],
        },
    )
    return True

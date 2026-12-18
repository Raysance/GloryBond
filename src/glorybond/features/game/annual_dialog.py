"""Small, per-campaign conversation window. No external chat history or registered tools."""

import asyncio
import json
import logging
import re
import secrets
import time
from collections import OrderedDict
from contextlib import suppress

from glorybond.features.game import annual_questions as questions


class Turns:
    def __init__(self, ttl=600, limit=384):
        self.rows = OrderedDict()
        self.ttl = ttl
        self.max = limit

    def read(self, owner, key, filters):
        now = time.monotonic()
        while self.rows and next(iter(self.rows.values()))[0] <= now:
            self.rows.popitem(last=False)
        if not key:
            return None
        previous = self.rows.get(key)
        if not previous or previous[1] != owner or previous[2] != filters:
            return None
        return previous[3], previous[4]

    def remember(self, owner, filters, previous, q, answer, sample=None):
        key = secrets.token_hex(16)
        self.rows[key] = (
            time.monotonic() + self.ttl,
            owner,
            dict(filters),
            previous[-1:] + [[q, answer[:420]]],
            sample,
        )
        if len(self.rows) > self.max:
            self.rows.popitem(last=False)
        return key


def parse_request(raw, heroes, mates):
    body = json.loads(raw)
    if type(body) != dict or body.keys() - {"q", "scope", "turn", "fresh"}:
        raise ValueError
    q = body.get("q")
    scope = body.get("scope", {})
    turn = body.get("turn", "")
    fresh = body.get("fresh", False)
    if (
        type(q) != str
        or not 1 <= len(q.strip()) <= 160
        or type(fresh) != bool
        or not q.isprintable()
        and any(not c.isprintable() and c not in "\t\n\r" for c in q)
    ):
        raise ValueError
    if (
        not questions.checked(scope, heroes, mates)
        or type(turn) != str
        or (turn and not re.fullmatch("[0-9a-f]{32}", turn))
    ):
        raise ValueError
    return q.strip(), scope, turn, fresh


def event(kind, value):
    return (questions.packed({"kind": kind, "value": value}) + "\n").encode()


async def answer_stream(owner, params, *, cache, turns, model, validate):
    question, scope, turn, force = params
    events = asyncio.Queue()
    prior, sample = turns.read(owner, turn, scope) or ([], None)

    async def emit(kind, text):
        validate()
        events.put_nowait(event(kind, text))

    async def run():
        refresh = None
        try:
            async with asyncio.timeout(28):
                view = cache.data
                if view is None:
                    await emit("phase", "正在读取战绩…")
                    view = await cache.get(False)
                refresh = asyncio.create_task(cache.get(force))
                answer = await questions.ask(
                    model,
                    question,
                    scope,
                    view,
                    prior,
                    emit,
                    renew=refresh,
                    sample=sample,
                )
                if answer["queried"]:
                    current = await refresh
                    answer["through"] = current.through
                validate()
                answer["turn"] = turns.remember(
                    owner,
                    scope,
                    prior,
                    question,
                    answer["text"],
                    answer.pop("_sample", None),
                )
                await emit("done", answer)
        except Exception as exc:  # noqa: BLE001 - never stream provider or archive details
            logging.getLogger(__name__).warning(
                "annual_query_unavailable kind=%s", type(exc).__name__
            )
            events.put_nowait(event("error", "unavailable"))
        finally:
            events.put_nowait(None)
            if refresh is not None:
                refresh.cancel()
                with suppress(Exception, asyncio.CancelledError):
                    await refresh

    task = asyncio.create_task(run())
    try:
        while True:
            packet = await events.get()
            if packet is None:
                break
            try:
                validate()
            except (OSError, PermissionError):
                yield event("error", "expired")
                break
            yield packet
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

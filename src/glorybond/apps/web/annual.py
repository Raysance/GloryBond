"""Annual activity. Short links only expose individually published profiles."""

import asyncio
import datetime as dt
import hmac
import logging
import os
import re
import secrets
import time
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from redis.exceptions import RedisError

from glorybond.apps.web.database import battle_at
from glorybond.apps.web.runtime_config import load_shared_config
from glorybond.config.players import load_players
from glorybond.features.game import annual_dialog, annual_questions
from glorybond.features.game.annual_cache import Views
from glorybond.storage import annual_reports as reports

log = logging.getLogger(__name__)
PUBLIC_SESSION = re.compile(rf"Annual ({reports.SHARE_KEY.pattern})\.([0-9a-f]{{32}})")
HEADERS = {
    "Cache-Control": "private, no-store, max-age=0",
    "X-Robots-Tag": "noindex, noarchive",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def unavailable(status=410):
    return HTTPException(status, "年报暂不可用", headers=HEADERS)


@lru_cache(maxsize=2)
def _players(runtime, stamp):
    values = load_shared_config(runtime)["StaticVariables"]
    return load_players(values), values


def reader_for(runtime, values, role):
    from glorybond.storage.annual_archive import AnnualArchive

    return AnnualArchive(
        runtime.nbot_root,
        values,
        role.player_key,
        os.environ["HOK_CHAT_READONLY_DSN"],
        annual_grant=role.annual_grant,
    )


@lru_cache(maxsize=4)
def _asset(path, stamp, sha):
    if path.is_symlink() or stamp[1] > 16_000_000:
        raise ValueError("Invalid media")
    data = path.read_bytes()
    if reports.digest(data) != sha:
        raise ValueError("Media digest mismatch")
    return data


def media_response(data, ext, etag, request):
    headers = {
        **HEADERS,
        "Cache-Control": "private, max-age=86400, immutable",
        "Accept-Ranges": "bytes",
        "ETag": etag,
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    status = 200
    length = len(data)
    if "range" in request.headers and request.headers.get("if-range", etag) == etag:
        match = re.fullmatch(
            r"bytes=([0-9]{0,10})-([0-9]{0,10})", request.headers["range"]
        )
        bounds = match.groups() if match else ("", "")
        a, b = bounds
        start = int(a) if a else max(0, length - int(b or 0))
        end = min(length - 1, int(b)) if b and a else length - 1
        if start > end:
            return Response(
                status_code=416,
                headers={**HEADERS, "Content-Range": f"bytes */{length}"},
            )
        status = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{length}"
        data = data[start : end + 1]
    headers["Content-Length"] = str(len(data))
    return Response(
        data if request.method != "HEAD" else b"",
        status,
        headers,
        media_type=reports.MEDIA[ext],
    )


def router(
    runtime,
    store,
    *,
    templates,
    battle_dsn,
    reader=reader_for,
    model_factory=annual_questions.model_client,
):
    routes = APIRouter(include_in_schema=False)
    directory = Path(runtime.data_dir) / "annual" / str(reports.YEAR)
    manifest = directory / "manifest.json"
    entry = (
        Path(__file__).with_name("templates")
        / "CommonPages"
        / "AnnualReport"
        / "entry.html"
    )
    turns = annual_dialog.Turns()
    views = Views()
    key = secrets.token_bytes(32)
    calls = asyncio.Semaphore(4)

    def load():
        config_stamp = reports.revision(runtime.config_file)
        manifest_stamp = reports.revision(manifest)
        players, values = _players(runtime, config_stamp)
        release = reports.bundle(runtime.data_dir, players)

        def validate():
            if (
                reports.revision(runtime.config_file) != config_stamp
                or reports.revision(manifest) != manifest_stamp
            ):
                raise PermissionError("Campaign changed")

        validate()
        return release, players, values, validate

    def shared(key_name, session=""):
        release, players, values, validate = load()
        role = release.public_role(players, key_name)
        # The key is public. Only conversation state is per tab and per release.
        owner = f"public:{role.binding}:{session}"
        access = reports.Access(
            owner, int(time.time()) + reports.LIFETIME, (role,), role
        )
        return release, values, access, validate

    def authorize(request, allow_public=False):
        token = request.headers.get("authorization", "")
        public = PUBLIC_SESSION.fullmatch(token) if allow_public else None
        if (
            (
                not public
                and not (
                    token.startswith("Bearer ") and reports.TICKET.fullmatch(token[7:])
                )
            )
            or request.headers.get("sec-fetch-site", "same-origin")
            not in {"same-origin", "none"}
            or request.headers.get("origin", "https://" + request.headers["host"])
            != "https://" + request.headers["host"]
        ):
            raise unavailable(403)
        try:
            if public:
                return shared(*public.groups())
            release, players, values, check = load()
            access = reports.resolve(store, release, players, token[7:])

            def validate():
                check()
                if access.until <= time.time():
                    raise PermissionError("Expired")

            validate()
            return release, values, access, validate
        except RedisError:
            raise unavailable(503) from None
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            raise unavailable() from None

    def sign(release, until):
        # This cookie grants access only to shared media. It cannot open a page or ask a question.
        payload = f"{release.version}:{until}".encode()
        return str(until) + "." + hmac.digest(key, payload, "sha256").hex()

    @routes.get("/annual/report")
    def launch():
        if not manifest.is_file():
            raise unavailable()
        return HTMLResponse(entry.read_text(encoding="utf-8"), headers=HEADERS)

    @routes.get(f"/{reports.YEAR}-report")
    async def short_report(request: Request):
        params = request.query_params
        if len(params) != 1 or len(params.getlist("key")) != 1:
            raise unavailable(404)
        try:
            args = await asyncio.to_thread(shared, params["key"])
        except (OSError, ValueError, KeyError, TypeError):
            raise unavailable(404) from None
        return await render(request, *args)

    @routes.get("/annual/battle")
    def annual_battle(request: Request, key: str, at: str):
        """The original battle page reads its usual JSON directly from /battle-data."""
        if not re.fullmatch(r"[0-9]{8}", at):
            raise unavailable(404)
        try:
            release, players, _, validate = load()
            role = release.public_role(players, key)
            person = players[role.player_key]
            stamp = dt.datetime.strptime(f"{reports.YEAR}{at}", "%Y%m%d%H%M").replace(
                tzinfo=dt.timezone(dt.timedelta(hours=8))
            )
            duration = release.battle_duration(role, stamp.strftime("%m.%d %H:%M"))
            seq = battle_at(
                battle_dsn,
                person["user_id"],
                person["role_id"],
                int(stamp.timestamp()),
                duration,
            )
            validate()
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            raise unavailable(404) from None
        return templates.TemplateResponse(
            request=request,
            name="CommonPages/BattleDetail.html",
            context={
                "filename": f"/battle-data/{seq}?roleid={person['role_id']}"
                if seq is not None
                else "",
                "annual_frame": True,
                "key": "",
            },
            headers={
                **{k: v for k, v in HEADERS.items() if k != "X-Frame-Options"},
                "Content-Security-Policy": "frame-ancestors 'self' file:",
            },
        )

    @routes.get("/annual/content")
    async def content(request: Request):
        return await render(request, *await asyncio.to_thread(authorize, request))

    async def render(request, release, values, access, validate):
        role = access.role
        if not role:
            return JSONResponse(
                {"roles": [r.game_name or r.name for r in access.choices]},
                headers=HEADERS,
            )
        compressed = any(
            x.strip() == "gzip"
            for x in request.headers.get("accept-encoding", "").split(",")
        )
        try:
            page = await asyncio.to_thread(release.content, role, compressed)
            validate()
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            raise unavailable() from None
        headers = {**HEADERS, "Vary": "Accept-Encoding"}
        if compressed:
            headers["Content-Encoding"] = "gzip"
        response = Response(page, media_type="text/html", headers=headers)
        response.set_cookie(
            "annual_asset",
            sign(release, access.until),
            secure=True,
            httponly=True,
            samesite="strict",
            max_age=max(1, access.until - int(time.time())),
            path="/annual/assets/",
        )
        try:
            views.prepare(
                views.open(release, role, lambda: reader(runtime, values, role))
            )
        except BlockingIOError:
            pass
        return response

    @routes.api_route("/annual/assets/{name}", methods=["GET", "HEAD"])
    def asset(request: Request, name: str):
        match = reports.ASSET.fullmatch(name)
        cookie = request.cookies.get("annual_asset", "")
        if not match or not re.fullmatch(r"[0-9]{10}\.[0-9a-f]{64}", cookie):
            raise unavailable(403)
        try:
            until = int(cookie.split(".")[0])
            release, *_ = load()
            if until <= time.time() or not hmac.compare_digest(
                sign(release, until), cookie
            ):
                raise unavailable(403)
            sha, ext = match.groups()
            path = directory / "assets" / name
            data = _asset(path, reports.revision(path), sha)
            return media_response(data, ext, f'"{sha}"', request)
        except (OSError, KeyError, ValueError, TypeError):
            raise unavailable(404) from None

    @routes.post("/annual/ask")
    async def ask(request: Request):
        release, values, access, validate = await asyncio.to_thread(
            authorize, request, True
        )
        role = access.role
        if not role:
            raise unavailable(403)
        if (
            request.headers.get("content-type", "").partition(";")[0].strip()
            != "application/json"
        ):
            raise unavailable(415)
        length = request.headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,4}", length) or int(length) > 2400:
            raise unavailable(413)
        raw = await request.body()
        if len(raw) != int(length):
            raise unavailable(400)
        try:
            if not await asyncio.to_thread(reports.allow_query, store, role):
                raise unavailable(429)
            view = views.open(release, role, lambda: reader(runtime, values, role))
            if view.data is None:
                async with asyncio.timeout(20):
                    await view.get()
            validate()
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - report never exposes infra failures
            log.warning("annual_view_unavailable kind=%s", type(exc).__name__)
            raise unavailable(503) from None
        try:
            params = annual_dialog.parse_request(
                raw, view.reader.heroes, view.data.friends
            )
        except (ValueError, TypeError, RecursionError):
            raise unavailable(400) from None
        if calls.locked():
            raise unavailable(429)

        async def stream():
            async with calls:
                async for packet in annual_dialog.answer_stream(
                    access.owner,
                    params,
                    cache=view,
                    turns=turns,
                    model=model_factory(),
                    validate=validate,
                ):
                    yield packet

        return StreamingResponse(
            stream(),
            media_type="application/x-ndjson",
            headers={**HEADERS, "X-Accel-Buffering": "no"},
        )

    return routes

"""Bot configuration/logging boundary for the private Camp SDK."""
import logging
import re
from time import monotonic

from hok_camp_client import CampError, download_battle_image
from glorybond.integrations.camp import query, capture_watch_frame, session_path

from glorybond.storage.files import append_hok_exception_log, refresh_login_credentials
from glorybond.config.settings import data_root
from glorybond.common import log_message


_WATCH_REASONS = frozenset({
    "hidden", "ambiguous_current_battle", "not_gaming", "unsupported_game_type",
    "watch_not_allowed", "missing_watch_route", "stream_wait_timeout",
    "awaiting_stream_notification", "battle_finished", "watch_limited",
    "watch_closed", "stream_session_error", "not_opened",
})
_WATCH_ERROR_CODES = frozenset({
    "watch_unavailable", "watch_active", "logged_out", "im_credentials", "im_login",
    "session_changed", "video_decode", "video_dependency", "protocol", "im_error",
})


def watch_reason(value):
    """Only expose the SDK's recognized public reason codes, never raw text."""
    return value if isinstance(value, str) and value in _WATCH_REASONS else "unknown"


def watch_error_code(value):
    if isinstance(value, str) and value in _WATCH_ERROR_CODES:
        return value
    if type(value) in (int, str) and re.fullmatch(r"-?\d{1,9}", str(value)):
        return str(value)
    return "unknown"


def wzry_battle_image_bytes(url, *, timeout=10):
    return download_battle_image(url, timeout=timeout)


def wzry_role_icon_url(value):
    """Keep role portraits on the public Tencent image hosts used by reports."""
    if not isinstance(value, str) or len(value) > 2048:
        return None
    url = value.strip()
    if re.fullmatch(r"https?://(?:[a-z0-9-]+\.)*(?:qq\.com|qpic\.cn|qlogo\.cn|gtimg\.cn|gtimg\.com)/\S+",
                    url, re.ASCII | re.IGNORECASE):
        return url
    return None


class WzryOfficialAPI:
    LOW_PRIORITY_PERIOD_SECONDS = 5

    @staticmethod
    def _get_official_impl(reqtype, userid=-1, roleid=0, gameseq=-1, gameSvrId=-1,
                           relaySvrId=-1, pvptype=-1, heroid=-1, rankId=-1, rankSegment=-1,
                           battle_id=-1, honor_adcode=156, *, last_time=0):
        refresh_login_credentials()
        try:
            return query(session_path(data_root), reqtype, userid, roleid, gameseq, gameSvrId,
                         relaySvrId, pvptype, heroid, rankId, rankSegment, battle_id,
                         honor_adcode, last_time=last_time)
        except Exception as exc:
            details = {"reqtype": reqtype, "error_type": type(exc).__name__}
            if isinstance(exc, CampError):
                details["code"] = exc.code
            try:
                append_hok_exception_log("Camp request failed", details)
            except Exception:
                log_message("HOK_EXCEPTION_LOG_WRITE_ERROR", logging.ERROR)
            raise


def wzry_watch_frame(userid, roleid, *, on_battle_info=None):
    started = monotonic()
    try:
        options = {"on_battle_info": on_battle_info} if on_battle_info is not None else {}
        result = capture_watch_frame(session_path(data_root), userid, roleid, **options)
        state = result.get("state")
        state = state if state in {"ready", "pending", "ended", "unavailable"} else "unknown"
        reason = watch_reason(result.get("reason"))
        log_message(f"WATCH_FRAME_RESULT state={state} reason={reason} "
                    f"reused={result.get('reused') is True} elapsed={monotonic() - started:.3f}",
                    logging.WARNING if state == "pending" else logging.INFO)
        return result
    except Exception as exc:
        response = exc.response if isinstance(exc, CampError) and isinstance(exc.response, dict) else {}
        code = watch_error_code(exc.code) if isinstance(exc, CampError) else "unknown"
        reason = watch_reason(response.get("reason"))
        log_message(f"WATCH_FRAME_ERROR type={type(exc).__name__} code={code} reason={reason} "
                    f"elapsed={monotonic() - started:.3f}", logging.WARNING)
        raise


def wzry_get_official(reqtype, userid=-1, roleid=0, gameseq=-1, gameSvrId=-1,
                      relaySvrId=-1, pvptype=-1, heroid=-1, rankId=-1, rankSegment=-1,
                      battle_id=-1, priority="normal", honor_adcode=156, *, last_time=0):
    return WzryOfficialAPI._get_official_impl(reqtype, userid, roleid, gameseq, gameSvrId,
        relaySvrId, pvptype, heroid, rankId, rankSegment, battle_id, honor_adcode, last_time=last_time)

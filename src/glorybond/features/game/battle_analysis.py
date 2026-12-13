"""Queue a completed daily export, then collect one report per paced tick."""

from datetime import date
import re

from glorybond.config.settings import data_root
from glorybond.integrations import camp
from glorybond.storage import battle_analysis as store, files


# A single busy response can be transient. Stop a failing batch before exhausting the queue.
BUSY_LIMIT = 3


def _is_five_vs_five(detail):
    battle = detail.get("battle") or {}
    if re.search(r"1v1|2v2|3v3|10v10", str(battle.get("mapName", "")), re.IGNORECASE):
        return False
    if len(detail.get("redRoles") or []) == len(detail.get("blueRoles") or []) == 5:
        return True
    # Standard 5v5 modes can have missing participant rows in saved details.
    return str(battle.get("gameType")) in {"4", "5", "9", "11", "14"}


def enqueue_daily_analyses(gameinfo, snapshot_date, *, on_error=None):
    """Reuse saved details; enqueue this batch without making Camp requests."""
    snapshot_date = date.fromisoformat(str(snapshot_date))
    result = dict(queued=0, existing=0, unsupported=0, missing_detail=0, failed=0)
    if not any(player.get("details") for player in gameinfo):
        return result
    # A storage outage aborts this additional collector before any Camp request.
    store.ensure_schema()
    seen = set()
    for player in gameinfo:
        for battle in player.get("details") or []:
            if battle.get("Source") == "player_client":
                continue
            try:
                game_seq = int(battle["GameSeq"])
                if game_seq <= 0 or game_seq in seen:
                    continue
                seen.add(game_seq)
                try:
                    detail = files.read_battle_detail(game_seq)
                except FileNotFoundError:
                    detail = None
                if not detail:
                    result["missing_detail"] += 1
                    continue
                if not _is_five_vs_five(detail):
                    result["unsupported"] += 1
                    continue
                player_id = (detail.get("head") or {}).get("playerId")
                if player_id in (None, "", 0, "0"):
                    raise ValueError("已保存对局详情缺少 head.playerId，无法获取营地回顾")
                params = battle.get("Params") or {}
                if int(params["gameseq"]) != game_seq:
                    raise ValueError("回顾请求与归档对局标识不一致")
                request = dict(player_id=player_id, game_seq=params["gameseq"],
                               game_server_id=params["gameSvrId"], relay_server_id=params["relaySvrId"])
                if any(request[key] in (None, "", -1, "-1")
                       for key in ("game_server_id", "relay_server_id")):
                    raise ValueError("已保存对局缺少回顾服务器标识")
                queued = store.enqueue_analysis(snapshot_date=snapshot_date, **request)
                result["queued" if queued else "existing"] += 1
            except Exception as error:
                result["failed"] += 1
                if on_error:
                    on_error(error)
    if result["queued"] or result["existing"]:
        store.activate_batch(snapshot_date)
    return result


def collect_next_analysis(*, on_error=None):
    """At most one request; the database keeps pacing and pending work on restart."""
    store.ensure_schema()
    failure = None
    result = {"status": "idle"}
    with store.next_analysis() as work:
        if work is not None:
            job, finish = work
            try:
                # Match the direct export's original URL string, not its bigint deduplication key.
                seq = job["request_game_seq"]
                if not isinstance(seq, str) or not seq.isascii() or not seq.isdecimal() or int(seq) != job["game_seq"]:
                    raise ValueError("回顾队列的对局号与原始请求不一致")
                payload = camp.get_battle_analysis(
                    camp.session_path(data_root), game_seq=seq, player_id=job["player_id"],
                    game_server_id=job["game_server_id"], relay_server_id=job["relay_server_id"])
                if not isinstance(payload, (dict, list)):
                    raise ValueError("营地回顾响应须为 JSON 对象或数组")
            except Exception as error:
                code = str(error.code) if isinstance(error, camp.CampError) else ""
                if getattr(getattr(error, "response", None), "status_code", None) == 429:
                    code = "429"
                busy_count = job["busy_count"] + 1 if code == "1" else 0
                paused = code in ("-30107", "429") or busy_count >= BUSY_LIMIT
                finish(error=error, busy_count=busy_count, paused_code=code if paused else None)
                if not busy_count or paused:
                    failure = error
                result = {"status": "failed", "game_seq": job["game_seq"],
                          "error_type": type(error).__name__, "error_code": code[:64],
                          "busy_count": busy_count, "batch_paused": paused}
            else:
                finish(payload=payload)
                result = {"status": "empty" if not payload else "saved", "game_seq": job["game_seq"]}
    # Only report an outcome after its database transaction has committed.
    if failure is not None and on_error:
        on_error(failure)
    return result

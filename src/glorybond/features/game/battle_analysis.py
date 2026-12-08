"""Archive reports for the matches in one completed daily export, without backfill."""

from datetime import date
import re

from glorybond.config.settings import data_root
from glorybond.integrations import camp
from glorybond.storage import battle_analysis as store, files


def _is_five_vs_five(detail):
    battle = detail.get("battle") or {}
    if re.search(r"1v1|2v2|3v3|10v10", str(battle.get("mapName", "")), re.IGNORECASE):
        return False
    if len(detail.get("redRoles") or []) == len(detail.get("blueRoles") or []) == 5:
        return True
    # Standard 5v5 modes can have missing participant rows in saved details.
    return str(battle.get("gameType")) in {"4", "5", "9", "11", "14"}


def collect_daily_analyses(gameinfo, snapshot_date, *, on_error=None):
    """Reuse saved details and make at most one analysis request per batch match."""
    snapshot_date = date.fromisoformat(str(snapshot_date))
    result = dict(saved=0, empty=0, existing_or_busy=0, unsupported=0, missing_detail=0, failed=0)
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
                with store.pending_analysis(game_seq) as save:
                    if save is None:
                        result["existing_or_busy"] += 1
                        continue
                    payload = camp.get_battle_analysis(camp.session_path(data_root), **request)
                    saved = save(payload, snapshot_date=snapshot_date,
                                 **{key: value for key, value in request.items() if key != "game_seq"})
                if saved:
                    result["saved"] += 1
                    result["empty"] += int(not payload)
                else:
                    result["existing_or_busy"] += 1
            except Exception as error:
                result["failed"] += 1
                if on_error:
                    on_error(error)
    return result

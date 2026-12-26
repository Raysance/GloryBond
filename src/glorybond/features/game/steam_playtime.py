"""Daily Steam lifetime-counter deltas aligned with the game archive batch."""

from datetime import date, datetime, timedelta
from threading import Lock
from zoneinfo import ZoneInfo

from glorybond.config.settings import bound_hour, bound_minute, confs, steam_userlist
from glorybond.integrations import api
from glorybond.storage import steam_playtime as store
from glorybond.time import current_timestamp

ZONE = ZoneInfo("Asia/Shanghai")
_collection_lock = Lock()


def _now():
    return datetime.fromtimestamp(current_timestamp(), ZONE)


def _scheduled_at(day):
    """Use the same configured boundary-minus-five-minutes as dump_today."""
    return datetime(day.year, day.month, day.day, bound_hour, bound_minute,
                    tzinfo=ZONE) - timedelta(minutes=5)


def collect_daily_snapshots(*, on_error=None):
    """One attempt per bound account/date, called by the daily archive batch."""
    with _collection_lock:
        if not steam_userlist or not confs.get("Steam", {}).get("api_key"):
            return {"saved": 0, "skipped": 0, "failed": 0}
        store.ensure_schema()
        result = {"saved": 0, "skipped": 0, "failed": 0}
        for steam_id in dict.fromkeys(str(value) for value in steam_userlist.values()):
            today = _now().date()
            if store.read_snapshots(steam_id, today, today):
                result["skipped"] += 1
                continue
            try:
                games = api.steam_api_owned_games(confs["Steam"]["api_key"], steam_id)
            except Exception:
                # Persist no remote body, URL, key or exception text.
                store.save_snapshot(steam_id, today, _now(), {}, status="unavailable")
                result["failed"] += 1
                if on_error:
                    on_error(RuntimeError("Steam 每日快照采集失败，该日保留未知时长"))
                continue
            games = {key: game for key, game in games.items()
                     if not api.steam_playtime_excluded(key)}
            observed_at = _now()
            if store.save_snapshot(steam_id, observed_at.date(), observed_at, games):
                result["saved"] += 1
        return result


def _parse_range(start_date, end_date):
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if start.isoformat() != start_date or end.isoformat() != end_date:
        raise ValueError("日期须为 YYYY-MM-DD")
    if end < start or (end - start).days >= 366:
        raise ValueError("日期须按先后顺序，单次最多查询366天")
    if end >= _now().date():
        raise ValueError("只能查询北京时间昨天及以前的日期，今日时长尚未完整采集")
    return start, end


def summarize_snapshots(rows, start, end, *, appid=None, offset=0, limit=20):
    """Attribute adjacent archive-batch observations to the interval's start date.

    Off-schedule observations, missing games, failed samples and counter rollbacks
    remain unknown. We do not interpolate outages or use first-seen lifetime as
    a day's playtime. Explicit observed times retain the approximation boundary.
    """
    if appid is not None and api.steam_playtime_excluded(appid):
        raise ValueError("Wallpaper Engine 不计入游戏时长统计")
    snapshots = {row["snapshot_date"]: row for row in rows}
    names = {key: game["name"][:100] for row in rows if row["status"] == "ok"
             for key, game in row["games"].items() if not api.steam_playtime_excluded(key)}
    if appid is not None:
        key = str(appid)
        names = {key: names.get(key, key)}
    totals = {key: {"appid": int(key), "name": name, "known_minutes": 0, "known_days": 0}
              for key, name in names.items()}
    days = []
    for number in range((end - start).days + 1):
        day = start + timedelta(days=number)
        before, after = snapshots.get(day), snapshots.get(day + timedelta(days=1))
        status = "ok"
        if not before or not after:
            status = "missing_snapshot"
        elif before["status"] != "ok" or after["status"] != "ok":
            status = "unavailable_snapshot"
        elif any(not (_scheduled_at(row["snapshot_date"]) <= row["observed_at"]
                      <= _scheduled_at(row["snapshot_date"]) + timedelta(hours=1))
                 for row in (before, after)):
            status = "outside_sampling_window"
        record = {"date": day.isoformat(), "status": status}
        for label, row in (("observed_from", before), ("observed_to", after)):
            record[label] = row["observed_at"].astimezone(ZONE).isoformat() if row else None
        for key, total in totals.items():
            minutes, reason = None, status
            if status == "ok":
                first, last = before["games"].get(key), after["games"].get(key)
                if first is None or last is None:
                    reason = "missing_game_baseline"
                elif last["minutes"] < first["minutes"]:
                    reason = "counter_decreased"
                else:
                    minutes = last["minutes"] - first["minutes"]
                    total["known_minutes"] += minutes
                    total["known_days"] += 1
            if appid is not None:
                record.update(minutes=minutes, status=reason)
        days.append(record)
    for total in totals.values():
        total["unknown_days"] = len(days) - total["known_days"]
        total["complete"] = total["unknown_days"] == 0
        if not total["known_days"]:
            total["known_minutes"] = None
        total["known_hours"] = (round(total["known_minutes"] / 60, 2)
                                if total["known_minutes"] is not None else None)
    games = sorted(totals.values(), key=lambda row: (-(row["known_minutes"] or 0), row["appid"]))
    page = games[offset:offset + limit]
    return {"start_date": start.isoformat(), "end_date": end.isoformat(), "timezone": str(ZONE),
            "day_boundary_time": _scheduled_at(start).strftime("%H:%M"),
            "method": "daily_lifetime_counter_difference", "estimated": True,
            "complete": bool(rows) and all(day["status"] == "ok" for day in days)
                        and all(game["complete"] for game in games),
            "games": page, "total_games": len(games),
            "next_offset": offset + limit if offset + limit < len(games) else None,
            "daily_status_counts": {status: sum(day["status"] == status for day in days)
                                    for status in sorted({day["status"] for day in days})},
            "days": days[:31] if appid is not None else [],
            "next_daily_start_date": days[31]["date"] if appid is not None and len(days) > 31 else None,
            "notes": "起止日期标签均包含；随王者每日导出批次采集，以次日减当日累计分钟计算采样区间时长。"
                     "日期D表示D日day_boundary_time至次日同一时刻附近的采样区间，并非零点自然日。"
                     "返回实际采样时间；首日、新游戏缺基线、漏采、隐私限制、采样时段外或累计值回退保持未知。"
                     "known_minutes仅合计可计算的天，不代表缺失日期为零；不能回填采集前历史。"
                     "未在快照出现的游戏无法列出。指定appid可查看该游戏逐日分钟及缺失原因；"
                     "每日明细每次最多31天，可将start_date设为next_daily_start_date续读，总计仍覆盖请求的整个范围。"}


def steam_playtime_process(realname, start_date, end_date, appid=None, offset=0, limit=20):
    if realname not in steam_userlist:
        raise ValueError("该玩家没有已登记的 Steam 账号")
    start, end = _parse_range(start_date, end_date)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("分页参数无效")
    if appid is not None and (type(appid) is not int or appid <= 0):
        raise ValueError("appid须为正整数")
    if appid is not None and api.steam_playtime_excluded(appid):
        raise ValueError("Wallpaper Engine 不计入游戏时长统计")
    rows = store.read_snapshots(steam_userlist[realname], start, end + timedelta(days=1))
    return {"player_key": realname,
            **summarize_snapshots(rows, start, end, appid=appid, offset=offset, limit=limit)}

"""Canonical display data for SQL-selected battle-list links."""

import re


def selected_battles(rows, columns):
    if columns != ["player_key", "game_seq"] and columns != ["game_seq", "player_key"]:
        raise ValueError("列表查询必须且只返回player_key和game_seq；聚合结果不能直接生成战绩列表")
    selected = []
    seen = set()
    for row in rows:
        key, seq = row.get("player_key"), row.get("game_seq")
        if (not isinstance(key, str) or not key.strip() or len(key) > 200
                or type(seq) not in (int, str) or not re.fullmatch(r"-?[0-9]{1,19}", str(seq))
                or not -(2 ** 63) <= int(seq) < 2 ** 63 or int(seq) == 0):
            raise ValueError("列表查询包含无效的玩家或对局标识")
        pair = (key, int(seq))
        if pair not in seen:
            seen.add(pair)
            selected.append(pair)
    return selected


def pack_battle_list(selected, canonical):
    by_pair = {(row["player_key"], int(row["game_seq"])): row for row in canonical}
    if any(pair not in by_pair for pair in selected):
        raise ValueError("部分玩家对局无法在相同查询范围内核实，请重新筛选；未生成链接")
    result = []
    for pair in selected:
        row = by_pair[pair]
        params = row.get("params") if isinstance(row.get("params"), dict) else {}
        params = {key: params[key] for key in ("gameSvrId", "relaySvrId", "pvptype", "stars")
                  if type(params.get(key)) in (int, str)}
        others = row.get("others")
        if isinstance(others, list):
            others = " ".join(value for value in others if isinstance(value, str))
        if not isinstance(others, str):
            others = ""
        if row.get("mvp") in (True, 1, "true", "1") and "MVP" not in others:
            others = (others + " MVP").strip()
        role = row.get("role_id")
        role = str(role) if role is not None and re.fullmatch(r"[0-9]+", str(role)) else None
        grade = row.get("game_grade")
        result.append({
            "realname": pair[0], "Nickname": row.get("nickname") or pair[0], "roleId": role,
            "GameSeq": str(pair[1]), "GameTime": row.get("game_time_epoch"),
            "Duration": row.get("duration_seconds"), "HeroName": row.get("hero_name"),
            "MapName": row.get("map_name"), "KillCnt": row.get("kill_count"),
            "DeadCnt": row.get("death_count"), "AssistCnt": row.get("assist_count"),
            "Result": row.get("result"), "GameGrade": float(grade) if grade is not None else None,
            "GradeMissing": grade is None, "Others": others, "Params": params,
            "Source": "player_client" if pair[1] < 0 else "camp",
            "RecordSource": row.get("record_source"),
            "DetailAvailable": bool(role and (row.get("detail_saved") or
                all(params.get(key) not in (None, "") for key in ("gameSvrId", "relaySvrId", "pvptype")))),
        })
    return result

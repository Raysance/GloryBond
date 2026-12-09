"""Small, source-faithful projections of archived Camp battle analysis JSON."""

import math


_TOWERS = dict(zip(map(str, range(1, 21)),
    ["上路一塔", "上路二塔", "上路高地塔", "中路一塔", "中路二塔", "中路高地塔",
     "下路一塔", "下路二塔", "下路高地塔", "水晶"] * 2))
_OBJECTIVES = {"8": "主宰", "9": "暴君", "10": "蓝buff", "11": "红buff",
               "17": "黑暗暴君", "26": "先知小主宰", "28": "风暴龙王"}


def _number(value):
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def _seconds(value):
    value = _number(value)
    return value / 1000 if value is not None else None


def _objects(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def compact_battle_analysis(payload, detail=None):
    """Retain all recorded fights/events and economy samples; omit trajectories."""
    if not isinstance(payload, dict):
        raise ValueError("已保存回顾不是可识别的JSON对象")
    detail = detail if isinstance(detail, dict) else {}
    names = {str((role.get("basicInfo") or {}).get("playerId")): (role.get("basicInfo") or {}).get("roleName")
             for role in _objects(detail.get("redRoles")) + _objects(detail.get("blueRoles"))}
    matches = {str(row.get("playerId")): row for row in _objects(payload.get("matchInfo"))}
    players, identities = {}, {}
    for index, base in enumerate(_objects(payload.get("playBaseInfoArr")), 1):
        match = matches.get(str(base.get("playID")), {})
        camp = str(base.get("acntCamp", ""))
        # Self-describing event references avoid repeated p1/p2 identifiers
        # silently changing heroes or sides when several matches are compared.
        player = f"{camp}:{match.get('heroName') or '未知英雄'}#{index}"
        identities[(camp, str(base.get("inBattleObjID")))] = player
        players[player] = {"name": names.get(str(base.get("playID"))) or match.get("roleName") or None,
                           "hero": match.get("heroName") or None,
                           "camp": int(camp) if camp in {"1", "2"} else None}

    def player(camp, obj):
        return identities.get((str(camp), str(obj)))

    fights, targets = {}, {}
    events = _objects(payload.get("keyEventArr")) + [event
        for group in _objects(payload.get("extendEventArr")) for event in _objects(group.get("eventList"))]
    for event in events:
        battle = event.get("battle")
        if event.get("eventType") == "battle" and isinstance(battle, dict):
            key = (str(battle.get("fightId")), battle.get("startTime"), battle.get("endTime"))
            # Repeated transport copies do not create extra fights. Prefer the
            # copy with more participant statistics, not a sum of both copies.
            if key not in fights or len(_objects(event.get("battleDetail"))) > len(_objects(fights[key].get("battleDetail"))):
                fights[key] = event
        target = event.get("dtData")
        if not isinstance(target, dict) or event.get("eventType") not in {"dragontower", "killbuff"}:
            continue
        kind, target_id = str(target.get("dtType")), str(target.get("dtID"))
        key = tuple(str(target.get(field)) for field in ("dtType", "dtID", "dtCamp", "killTime", "killerCamp", "killerId"))
        if key not in targets:
            targets[key] = {
                "kind": kind, "time": _seconds(target.get("killTime")),
                "target": (_TOWERS if kind == "2" else _OBJECTIVES if kind == "1" else {}).get(target_id)
                          or f"未知目标（类型{kind}，编号{target_id}）",
                "target_camp": _number(target.get("dtCamp")),
                "killer_camp": _number(target.get("killerCamp")),
                "killer": player(target.get("killerCamp"), target.get("killerId")), "participants": [],
            }
        for participant in _objects(target.get("kills")):
            ref = player(participant.get("camp"), participant.get("killerId"))
            if ref and ref not in targets[key]["participants"]:
                targets[key]["participants"].append(ref)

    teamfights = []
    for event in fights.values():
        battle = event["battle"]
        stats = {(str(row.get("camp")), str(row.get("objID"))): row for row in _objects(event.get("battleDetail"))}
        participants = list(dict.fromkeys(
            [(str(row.get("camp")), str(row.get("objID"))) for row in _objects(battle.get("joinMemInfo"))] + list(stats)))
        measures = {}
        for key in participants:
            row = stats.get(key, {})
            hard, soft = _number(row.get("hardctrlTotal")), _number(row.get("softctrlTotal"))
            measures[key] = [_number(row.get("hurtTotal")), _number(row.get("behurtTotal")),
                             _number(row.get("therapicTotalExcludeSelf")),
                             2 * hard + soft if hard is not None and soft is not None else None]
        totals = {}
        for camp in {key[0] for key in participants}:
            values = [measures[key] for key in participants if key[0] == camp]
            totals[camp] = [sum(column) if all(value is not None and value >= 0 for value in column) else None
                            for column in zip(*values)]
        rows = []
        unavailable_shares = {}
        for camp, values in totals.items():
            missing = {field: "missing_measurements" if value is None else "zero_recorded_total"
                       for field, value in zip(("damage", "taken", "healing", "control"), values)
                       if value is None or value == 0}
            if missing:
                unavailable_shares[camp] = missing
        for key in participants:
            values = measures[key]
            ultimate = _number(stats.get(key, {}).get("ultimateskillCnt"))
            rows.append({"player": player(*key), "camp": _number(key[0]),
                **{field: round(value / total * 100, 1) if value is not None and total is not None and total > 0 else None
                   for field, value, total in zip(("damage_pct", "taken_pct", "healing_pct", "control_pct"), values, totals[key[0]])},
                "ultimate": "recorded" if ultimate is not None and ultimate > 0 else "not_recorded" if ultimate == 0 else "unknown"})
        kills = [{"time": _seconds(row.get("time")), "killer": player(row.get("killerCamp"), row.get("killerObjID")),
                  "victim": player(row.get("camp"), row.get("objID"))} for row in _objects(battle.get("killInfo"))]
        teamfights.append({"id": str(battle.get("fightId", "")), "start": _seconds(battle.get("startTime")),
                           "end": _seconds(battle.get("endTime")), "participants": rows,
                           "unavailable_shares": unavailable_shares,
                           "kills": sorted(kills, key=lambda row: (row["time"] is None, row["time"] or 0))})
    ordered = sorted(targets.values(), key=lambda row: (row["time"] is None, row["time"] or 0))
    for ref, entry in players.items():
        appearances = [row for fight in teamfights for row in fight["participants"] if row["player"] == ref]
        entry["recorded_fight_count"] = len(appearances)
        entry["ultimate_recorded_fight_count"] = sum(row["ultimate"] == "recorded" for row in appearances)
    economy = payload.get("ecoDistance")
    gold1, gold2 = _number(payload.get("camp1Gold")), _number(payload.get("camp2Gold"))
    return {
        "players": players,
        "record_counts": {"teamfights": len(teamfights), "towers": sum(row["kind"] == "2" for row in ordered),
                          "objectives": sum(row["kind"] != "2" for row in ordered)},
        "teamfights": sorted(teamfights, key=lambda row: (row["start"] is None, row["start"] or 0)),
        "towers": [{k: v for k, v in row.items() if k != "kind"} for row in ordered if row["kind"] == "2"],
        "objectives": [{k: v for k, v in row.items() if k != "kind"} for row in ordered if row["kind"] != "2"],
        "economy_diff": {"direction": "camp1_minus_camp2", "start_second": 30, "interval_seconds": 30,
            "values": [_number(value) for value in economy] if isinstance(economy, list) else None,
            "final_difference": gold1 - gold2 if gold1 is not None and gold2 is not None else None},
        "missing_sections": [key for key in ("playBaseInfoArr", "matchInfo", "keyEventArr", "extendEventArr", "ecoDistance")
                             if not isinstance(payload.get(key), list)],
        "notes": ["事件时间为局内秒；game_started_at是程序计算的开局时间，不能再减对局时长。玩家引用包含阵营和英雄，只在当前game_seq内解释，不能套用另一局名单。",
                  "百分比按本波、本阵营已列参战者计算；治疗排除自身，控制权重为2×硬控+软控，不是控制秒数。null的原因见unavailable_shares：zero_recorded_total表示该阵营源统计合计为0，missing_measurements表示至少一人的源值缺失或无效。前者不能说成源字段缺失，也不证明实际没有治疗或控制。未列出的指标可计算。",
                  "大招recorded仅表示源字段有正数记录，not_recorded不证明没有释放，unknown表示字段缺失；不作为准确释放次数。治疗、控制保留源统计的不确定性。",
                  "未出现在参与者列表、零伤害或未记录大招不能单独证明不参团或不团队。没有位置、兵线、视野及沟通信息，不能据少人数交锋断言脱队、抓单、站位或是否赶得上支援。",
                  "kills逐项给出最后击杀者和被击杀者。塔/龙/buff参与者只包含源记录列出的人；空数组不表示无人参与，null不表示没有击杀。target_camp保留源目标阵营字段，不代表龙的击杀归属。",
                  "目标事件参与名单不是完整攻防/争夺过程；没有列在被推塔或被拿龙的参与者中，不能推断没有防守或争夺。某方击杀目标不证明目标所在位置或发生反野。",
                  "经济差保留全部30秒采样，不插值；正数为阵营1领先。final_difference单独保留，未伪造末尾时间点。"],
    }

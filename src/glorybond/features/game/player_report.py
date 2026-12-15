"""Single-player current and historical battle-report workflow."""

import re

from glorybond import runtime as dmc
from glorybond.storage.files import list_history_dates_descending, read_history_date, read_personal_history, web_history_json_path, write_daily_history_export, writerl
from glorybond.config.settings import player_enabled, fin, namenick, roleidlist, serr, userlist


def _zfunc_attr(name):
    from glorybond.features import facade as zfunc

    return getattr(zfunc, name)


def extract_single_history_query(text):
    if "昨天" in text or "昨日" in text:
        return [1, [1]]
    if "前天" in text:
        return [1, [2]]
    range_match = re.search(r"(\d+)-(\d+)$", text)
    if range_match:
        return [2, [int(range_match.group(1)), int(range_match.group(2))]]
    day_match = re.search(r"(\d+)$", text)
    if day_match:
        return [1, [int(day_match.group(1))]]
    return [0, []]


def latest_battle_params(details):
    """Daily details are chronological; use the last game regardless of mode."""
    if not details:
        return None
    last_battle = details[-1]
    params = dict(last_battle.get("Params") or {})
    params["gameseq"] = params.get("gameseq") or last_battle.get("GameSeq")
    if not params["gameseq"]:
        return None
    return {"gameSvrId": "", "relaySvrId": "", "pvptype": 0, **params}


def single_process(received_message):
    from glorybond.time import calc_gap, current_timestamp, stamp_to_time, time_delta, time_r, time_r_delta, time_sul

    message = ""
    poke_names = []
    gameinfo = []
    ai_feedback = "$" not in received_message
    battle_exists = True
    show_map_count_total = False
    last_battle_params = None
    matching_name = _zfunc_attr("extract_name")(received_message)

    def is_target(row):
        return (row.get("key") == matching_name
                and str(row.get("id", userlist[matching_name])) == str(userlist[matching_name])
                and (not row.get("roleid") or str(row["roleid"]) == str(roleidlist[matching_name])))

    if not matching_name:
        return ["未能确定玩家，请使用唯一的玩家键查询。", [], False, None, None]
    if not player_enabled(matching_name, "personal_report"):
        return ["该玩家未开启个人战绩查询。", [], False, None, None]
    else:
        last_request = dmc.LastSingleRequestTime.get(matching_name, stamp_to_time(0))
        if calc_gap(time_r(), last_request) < 5:
            return None
        dmc.LastSingleRequestTime[matching_name] = time_r()

        exhibit_date = str(time_sul().strftime("%m-%d"))
        web_artifacts = _zfunc_attr("WebArtifacts")
        filename_hashed = web_artifacts.make_hash(round(current_timestamp() * 1000000))
        website_path = web_history_json_path(filename_hashed)
        history_query = extract_single_history_query(received_message)
        battle_visible = True

        if history_query[0] == 1:
            ai_feedback = False
            show_map_count_total = True
            traceback_count = history_query[1][0]
            traceback_date = str(time_r_delta(traceback_count).strftime("%Y-%m-%d"))
            exhibit_date = str(time_r_delta(traceback_count).strftime("%m-%d"))
            available_dates = set(list_history_dates_descending())
            histories = (read_history_date(traceback_date) or []) if traceback_date in available_dates else []
            gameinfo = next((history for history in histories
                             if is_target(history)), None)
            if gameinfo is None:
                return [f"未收录【{namenick[matching_name]}】在 {traceback_date} 的战绩，暂时无法生成该日期的战报。",
                        [], False, None, roleidlist[matching_name]]
            if "roleid" not in gameinfo:
                gameinfo["roleid"] = str(roleidlist[gameinfo["key"]])
            if "visible" not in gameinfo:
                gameinfo["visible"] = True
            try:
                personal_payload = read_personal_history(
                    traceback_date,
                    userlist[matching_name], roleidlist[matching_name],
                    unique_daily_entry={row.get("key") for row in histories
                                        if str(row.get("id")) == str(userlist[matching_name])} == {matching_name},
                )
                if not personal_payload:
                    raise FileNotFoundError(
                        f"personal snapshot missing: {traceback_date}/{userlist[matching_name]}"
                    )
                writerl(website_path, personal_payload)
            except Exception:
                exhibit_date += " 链接失效"
            website_link = web_artifacts.history_route_link(
                filename_hashed,
                "single_oneday",
            )
        elif history_query[0] == 2:
            ai_feedback = False
            show_map_count_total = True
            lost_info_dates = []
            traceback_from, traceback_to = history_query[1]
            if traceback_from < traceback_to:
                traceback_to, traceback_from = traceback_from, traceback_to
            traceback_date_from = time_r_delta(traceback_from)
            traceback_date_to = time_r_delta(traceback_to)
            available_dates = set(list_history_dates_descending())

            raw_gameinfo = []
            scan_date = traceback_date_from
            while scan_date <= traceback_date_to:
                scan_date_text = scan_date.strftime("%Y-%m-%d")
                matching_history = None
                if scan_date_text in available_dates:
                    histories = read_history_date(scan_date_text) or []
                    matching_history = next(
                        (
                            history
                            for history in histories
                            if is_target(history)
                        ),
                        None,
                    )
                if matching_history is not None:
                    raw_gameinfo.append(matching_history)
                else:
                    lost_info_dates.append(scan_date.strftime("%m-%d"))
                scan_date = time_delta(scan_date, 1)
            if not raw_gameinfo:
                date_range = f"{traceback_date_from:%Y-%m-%d} 至 {traceback_date_to:%Y-%m-%d}"
                return [f"未收录【{namenick[matching_name]}】在 {date_range} 的战绩，暂时无法生成该区间的战报。",
                        [], False, None, roleidlist[matching_name]]
            lost_info = (
                f"（缺少 {'、'.join(lost_info_dates)} 的归档，仅统计已收录日期）" if lost_info_dates else ""
            )
            exhibit_date = (
                f"{traceback_date_from.strftime('%m-%d')} - "
                f"{traceback_date_to.strftime('%m-%d')} {lost_info}"
            )
            writerl(website_path, raw_gameinfo)
            gameinfo = _zfunc_attr("merge_crossday_gamedata")(raw_gameinfo)
            website_link = web_artifacts.history_route_link(
                filename_hashed,
                "single_period",
                extra={
                    "DateFrom": traceback_date_from.strftime("%m-%d"),
                    "DateTo": traceback_date_to.strftime("%m-%d"),
                },
            )
        else:
            today_sul_date = time_sul().strftime("%Y-%m-%d")
            gameinfo = _zfunc_attr("wzry_data")(
                matching_name,
                website_path,
                sync_battle_visibility=True,
                target_date=today_sul_date,
            )
            write_daily_history_export(today_sul_date, [gameinfo])

            battle_visible = gameinfo["visible"]
            last_battle_params = latest_battle_params(gameinfo["details"])
            if gameinfo["gaming_info"]:
                dmc.spoiler_cache = {
                    "time": current_timestamp(),
                    "realname": matching_name,
                    "battleID": gameinfo["gaming_info"]["battle_id"],
                }
            website_link = web_artifacts.history_route_link(
                filename_hashed,
                "single_oneday",
            )

        gameinfo["btl_aver"] = _zfunc_attr("calculate_official_battle_average")(
            gameinfo.get("details", [])
        )
        gameinfo["btl_contribute_aver"] = _zfunc_attr(
            "calculate_official_battle_contribution_average"
        )(
            gameinfo.get("details", []),
            gameinfo.get("roleid", roleidlist[matching_name]),
        )

        win_content = (
            "\n".join(
                [
                    f"              -{map_name}WIN：{map_count[0]} "
                    f"{f' / {map_count[1]}' if show_map_count_total else ''}"
                    for map_name, map_count in gameinfo["map_cnt"].items()
                ]
            )
            + "\n"
        )
        analyses = _zfunc_attr("Analyses")
        expert_hero_info = analyses.get_expert_hero(userlist[matching_name])
        if matching_name not in expert_hero_info:
            expert_hero_content = ""
        else:
            hero_values = expert_hero_info[matching_name][0]
            expert_hero_content = (
                f"最拿手英雄：{list(hero_values.keys())[0]},"
                f"拿手程度：{list(hero_values.values())[0]}\n"
            )
        gaming_content = ""
        if gameinfo["gaming_info"]:
            gaming = gameinfo["gaming_info"]
            gaming_content = (
                f"👀{namenick[matching_name]}正在{gaming['map_name']}中玩"
                f"{gaming['hero_name']}，{gaming['duration_minute']}分钟前开局，快去看看。\n\n"
            )
        if gameinfo["visible"] and "排位" in gameinfo["map_cnt"]:
            star_up_content = f"      相比前一天 +⭐: {gameinfo['star_up']}\n"
        else:
            star_up_content = ""
        if gameinfo["visible"] and "巅峰" in gameinfo["map_cnt"]:
            peak_up_content = "      相比前一天 巅峰分: \n"
            for score in gameinfo["peak_up"]:
                peak_up_content += f"             {score[0]} --> {score[1]}\n"
        else:
            peak_up_content = ""

        if battle_visible:
            message += (
                f"{gaming_content}"
                f"🚩{gameinfo['nickname']}({exhibit_date})的战报:\n"
                f"        场次：{gameinfo['today_num']}\n"
                f"{win_content}"
                f"        平均评分: "
                f"{gameinfo['btl_aver'] if gameinfo['btl_aver'] != fin else serr}\n"
                f"        平均贡献: {gameinfo.get('btl_contribute_aver', 0):.2f}\n"
                f"      当前段位: {str(gameinfo['rank_name'])+' '+str(gameinfo['rank_star'])+'⭐' if gameinfo.get('profile_available', True) else '未取得'}\n"
                f"{star_up_content}{peak_up_content}"
            )
            message += website_link + "\n\n"
            if gameinfo["today_num"] == 0:
                ai_feedback = False
                battle_exists = False
            poke_names.append(gameinfo["nickname"])
            ai_gameinfo = []
            allowed_keys = {
                "GameTime",
                "HeroName",
                "MapName",
                "StarAfterGame",
                "PeakGradeAfterGame",
                "PeakGradeBeforeGame",
                "KillCnt",
                "DeadCnt",
                "AssistCnt",
                "Result",
                "GameGrade",
                "Duration_Second",
                "Others",
            }
            for detail in gameinfo["details"]:
                ai_gameinfo.append(
                    {
                        key: value
                        for key, value in detail.items()
                        if key in allowed_keys and value != -1
                        and not (key == "GameGrade" and detail.get("GradeMissing"))
                        and {"KillCnt": "击杀", "DeadCnt": "死亡", "AssistCnt": "助攻"}.get(key) not in detail.get("DataMissing", [])
                    }
                )
            if ai_feedback and player_enabled(matching_name, "ai_chat"):
                message += _zfunc_attr("ai_parser")(
                    [str(ai_gameinfo), message, received_message],
                    "single_player",
                ) + "\n"
        else:
            message += (
                f"{gaming_content}"
                f"🚩{gameinfo['nickname']}({exhibit_date})的战报:\n"
                "              -战绩不可见\n"
                f"      当前段位: {gameinfo['rank_name']} {gameinfo['rank_star']}⭐\n"
                f"{star_up_content}{peak_up_content}"
            )

    return [
        message,
        poke_names,
        battle_exists,
        last_battle_params,
        roleidlist[matching_name],
    ]

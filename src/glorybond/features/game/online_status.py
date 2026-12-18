"""Concurrent Honor of Kings and Steam online-status aggregation."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from glorybond.config.settings import selected_players, confs, data_root, player_client_config, roleidlist, steam_userlist, userlist
from glorybond.integrations import camp
from glorybond.time import current_epoch_seconds, epoch_to_text


def _zfunc_call(name, *args, **kwargs):
    from glorybond.features import facade as zfunc

    return getattr(zfunc, name)(*args, **kwargs)


def _registered_role(roles, roleid):
    if isinstance(roles, list):
        return next((item for item in roles if isinstance(item, dict)
                     and str(item.get("roleId")) == str(roleid)), None)
    return None


def _online_role(profile, roleid):
    roles = profile["roleList"]
    if not isinstance(roles, list):
        raise ValueError("营地角色列表格式异常")
    role = _registered_role(roles, roleid)
    # Some single-role replies omit the ID. Never borrow a different role's identity.
    if (role is None and len(roles) == 1
            and isinstance(roles[0], dict) and "roleId" not in roles[0]):
        role = roles[0]
    if role is None:
        return None
    state = role.get("gameOnline")
    if type(state) is not int or state not in (0, 1, 2):
        raise ValueError("营地资料未返回有效在线状态")
    if state and not role.get("roleName"):
        raise ValueError("营地资料未返回玩家昵称")
    return role


def _current_game(result, _roleid):
    if not result["isGaming"]:
        return None
    if not isinstance(result.get("gaming"), dict):
        raise ValueError("营地对局格式异常")
    return result["gaming"]


def _status_role(profile, roleid):
    if not isinstance(profile, dict):
        raise ValueError("营地个人资料格式异常")
    return _registered_role(profile.get("roleList"), roleid)


def _secondary_reason(exc):
    """Never forward a session file, raw response or SDK account identifier."""
    code = getattr(exc, "code", None)
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if status == 429 or str(code) == "-30107":
        return "请求受限，HTTP 429" if status == 429 else "请求受限，错误码 -30107"
    if code == "account_conflict":
        return "无法确认主副号为不同账号"
    if code == "logged_out" or str(code) in {"-30003", "-30314"}:
        return "登录态不可用"
    if type(status) is int:
        return f"HTTP {status}"
    if type(code) is int:
        return f"营地错误码 {code}"
    if isinstance(exc, (KeyError, TypeError, ValueError)):
        return "返回数据格式异常"
    if isinstance(exc, TimeoutError):
        return "请求超时"
    return type(exc).__name__


class _OnlineBatch:
    """Only retry the failed or still pending reads through the normal primary client."""

    def __init__(self):
        self.secondary = camp.session_path(data_root, online=True).is_file()
        self.stopped = threading.Event()
        self.lock = threading.Lock()
        self.warning = ""

    def query(self, parse, **params):
        if self.secondary and not self.stopped.is_set():
            try:
                result = camp.online_pool.query(data_root, self.stopped, **params)
                if result is not None or not self.stopped.is_set():
                    return parse(result, params["roleid"])
            except Exception as exc:
                self.stopped.set()
                with self.lock:
                    if not self.warning:
                        self.warning = f"营地在线查询副号异常（{_secondary_reason(exc)}），未完成的请求已转主号按每秒 1 次补查。"
                        logging.warning("CAMP_ONLINE_FALLBACK %s", self.warning)
        return parse(_zfunc_call("wzry_get_official", **params), params["roleid"])


def player_status_process(realname):
    """Read one configured Camp role's current state and last offline record."""
    if realname not in userlist or realname not in roleidlist:
        raise ValueError("玩家未登记营地账号或角色")
    userid, roleid = userlist[realname], roleidlist[realname]
    if not userid or not roleid:
        raise ValueError("玩家未登记营地账号或角色")
    batch = _OnlineBatch()
    role = batch.query(_status_role, reqtype="profile", userid=userid, roleid=roleid)
    state_value = role.get("gameOnline") if role is not None else None
    state = {0: "offline", 1: "online", 2: "playing"}.get(state_value, "unknown") \
        if type(state_value) is int else "unknown"
    offline_time = role.get("offlineTime") if role is not None else None
    offline_at = None
    if type(offline_time) is int and offline_time > 0:
        try:
            offline_at = epoch_to_text(offline_time, "%Y-%m-%dT%H:%M:%S+08:00", "Asia/Shanghai")
        except (ValueError, OverflowError, OSError):
            pass
    state_text = {"offline": "离线", "online": "在线", "playing": "游戏中", "unknown": "未知"}[state]
    lines = [f"当前游戏状态：{state_text}",
             "上次游戏离线时间：" + (offline_at if offline_at else "未知/不可用")]
    if role is None:
        lines.append("营地资料未返回目标角色。")
    if batch.warning:
        lines.append(batch.warning)
    lines.append("时间为北京时间，来源为本次营地个人资料查询。此接口不提供上次登录时间；"
                 "上次离线记录不代表当前离线，不能据此断言多久没上线，也不能用最近对局时间补齐。")
    return {"text": "\n".join(lines), "data": {
        "player_key": realname, "source": "camp_profile", "role_found": role is not None,
        "checked_at": epoch_to_text(current_epoch_seconds(), "%Y-%m-%dT%H:%M:%S+08:00", "Asia/Shanghai"),
        "game_state": state, "last_offline_at": offline_at,
        "last_offline_timestamp": offline_time if offline_at is not None else None,
    }}


def _battle_group_key(state, identity):
    """Prefer desk identity, then an exact complete snapshot for missing desks."""
    battle = state.get("battle_id") or {}
    values = tuple(battle.get(key) for key in ("relay_entity", "desk_id", "creation_sequence"))
    if all(type(value) is int and 0 <= value < 2**32 for value in values) and any(values):
        return ("battle", *values)

    mode = state.get("current_mode") or {}
    map_type, map_id = mode.get("map_type"), mode.get("map_id")
    elapsed = state.get("game_elapsed_seconds")
    members, capacity = state.get("current_team_members"), state.get("team_capacity")
    snapshot = (map_type, map_id, elapsed, members, capacity)
    if (all(type(value) is int for value in snapshot)
            and map_type > 0 and map_id > 0 and elapsed >= 0 and 0 < members <= capacity):
        return ("snapshot", *snapshot)
    return ("player", *identity)


def _client_online_report(names=None):
    """Read the shared online snapshot for the enabled roles."""
    from glorybond.features.game.player_client import _text
    from glorybond.time import elapsed_minutes_text

    if names is None:
        names = selected_players(userlist, 'online')
    bindings = player_client_config.get("players", {})
    allowed = {(str(bindings[key]["uid"]), str(bindings[key]["logic_world_id"])): bindings[key]
               for key in names if key in bindings}
    if not allowed:
        return {"online_cnt": 0, "text": ""}
    snapshot = _zfunc_call("player_client_online_snapshot")
    if not isinstance(snapshot, dict) or snapshot.get("complete") is not True:
        raise ValueError("Incomplete client friend snapshot")
    games, teams, idle, online_only, seen = {}, [], [], [], set()
    for state in snapshot["players"]:
        ref = state.get("player") or {}
        identity = str(ref.get("uid")), str(ref.get("logic_world_id"))
        if identity not in allowed or identity in seen:
            continue
        if state.get("online") is not True or state.get("hidden") is True:
            continue
        seen.add(identity)
        name = _text(state.get("name")) or _text(allowed[identity].get("nickname"))
        mode = _text((state.get("current_mode") or {}).get("name"))
        members, capacity = state.get("current_team_members"), state.get("team_capacity")
        size = ""
        if type(members) is int and members > 0:
            size = f"{members}/{capacity}" if type(capacity) is int and capacity >= members else f"{members}人"
        party = {1: "单排", 2: "双排", 3: "三排", 5: "五排"}.get(state.get("ranked_party_size"), "")
        player = {"name": name, "mode": mode, "size": size, "party": party,
                  "hero": _text(state.get("hero_name")), "elapsed": state.get("game_elapsed_seconds")}
        if state.get("is_in_game") is True:
            key = _battle_group_key(state, identity)
            games.setdefault(key, []).append(player)
        elif state.get("game_state") in {"team", "waiting_multiplayer"} or state.get("game_substate") in {"room_or_team", "match_queue"}:
            teams.append(player)
        elif state.get("game_state") is None:
            online_only.append(player)
        else:
            idle.append(player)

    if not seen:
        return {"online_cnt": 0, "text": ""}
    matches = []
    message = f"在线 {len(seen)} 人\n─────────────\n"
    for players in games.values():
        first = players[0]
        common_party = (first["party"], first["size"]) if first["party"] and all(
            (p["party"], p["size"]) == (first["party"], first["size"]) for p in players) else None
        mode = next((p["mode"] for p in players if p["mode"]), "")
        header = ["🎮", mode, *(common_party or ())]
        message += " ".join(value for value in header if value)
        elapsed = [p["elapsed"] for p in players if type(p["elapsed"]) is int and p["elapsed"] >= 0]
        matches.append({"mode": " ".join(header[1:]).strip(), "duration": max(elapsed) // 60 if elapsed else None,
                        "players": [dict(p, job="" if common_party else f"{p['party']} {p['size']}".strip())
                                    for p in players]})
        if elapsed:
            message += "  " + elapsed_minutes_text(max(elapsed))
        message += "\n"
        for player in players:
            fields = [player["name"], player["hero"]]
            if not common_party:
                fields.extend((player["party"], player["size"]))
            message += "   • " + "  ".join(value for value in fields if value) + "\n"
        message += "\n"
    if teams or idle or online_only:
        if games:
            message += "─────────────\n"
        for player in teams:
            context = " ".join(value for value in (player["mode"], player["size"]) if value)
            message += f"👥 {player['name']}" + ("  " + context if context else "") + "\n"
        for player in idle:
            message += f"💤 {player['name']}\n"
        for player in online_only:
            message += f"🟢 {player['name']}  在线\n"
    waiting = [dict(name=p["name"], job=f"{p['mode']} {p['size']}".strip(), status="组队中") for p in teams]
    return {"online_cnt": len(seen), "text": message.rstrip("\n"), "matches": matches,
            "idle": waiting + [{"name": p["name"]} for p in idle + online_only]}


def _online_image(matches, idle, steam, *, friends_only, partial):
    """Resolve only the public artwork needed by this QQ reply."""
    from glorybond.config.settings import HeroList
    from glorybond.integrations import api
    from glorybond.rendering.gen_online_status import render
    from glorybond.storage import files

    checked = epoch_to_text(current_epoch_seconds(), "%m月%d日  %H:%M", "Asia/Shanghai")
    template = player_client_config.get("hero_avatar_url_template")
    hero_ids = {name: key for key, name in HeroList.items()} if friends_only else {}
    portraits = [p.get("avatar") for p in idle]
    for match in matches:
        for player in match["players"]:
            portraits.append(player.get("avatar"))
            hero_id = str(player.get("hero_id") or hero_ids.get(player.get("hero")) or "")
            if template and hero_id.isascii() and hero_id.isdigit() and hero_id != "0":
                player["icon"] = template.format(hero_id=hero_id)
                portraits.append(player["icon"])
    images = files.load_battle_report_images(portraits)
    app_ids = {row["appid"] for row in steam if row["appid"]}
    if app_ids:
        try:
            apps = api.steam_app_assets(app_ids)
        except Exception as exc:
            logging.warning("ONLINE_STEAM_ASSETS_FAILED: %s", type(exc).__name__)
            apps = {}
        for row in steam:
            app = apps.get(row["appid"], {})
            row["icon"] = app.get("icon")
            row["game"] = row["game"] or app.get("name")
    steam_images = (row.get(key) for row in steam for key in ("avatar", "icon"))
    images.update(files.load_battle_report_images(steam_images, download=api.steam_image_bytes))
    image = render(matches, idle, steam, images, platform_icons=files.load_online_status_icons(),
                   checked=checked, friends_only=friends_only, partial=partial)
    return files.save_online_status_image(image)


def _steam_online(executor, with_image, errors):
    """Collect summaries while Camp runs, then ask only for the games visible here."""
    from glorybond.integrations import api

    def summary(steam_id):
        return api.steam_api_user_status(confs["Steam"]["api_key"], steam_id)

    pending = {}
    for name, steam_id in steam_userlist.items():
        sid = str(steam_id)
        if sid not in pending:
            pending[sid] = (name, executor.submit(summary, steam_id))

    players = {}
    for sid, (name, future) in pending.items():
        try:
            result = future.result()
            if not result or str(result.get("steamid", sid)) != sid:
                continue
            game = str(result.get("gameextrainfo") or "").strip()
            appid = str(result.get("gameid") or "")
            if not (appid.isascii() and appid.isdigit() and len(appid) <= 10 and 0 < int(appid) < 2**32):
                appid = ""
            if result.get("personastate", 0) > 0 or game or appid:
                players[sid] = {
                    "name": result.get("personaname") or name,
                    "avatar": api.steam_avatar_url(result) if with_image else None,
                    "game": game, "appid": appid,
                }
        except Exception as exc:
            errors.append(_zfunc_call("_build_traversal_error", "online.steam_status", name,
                                      {"steam_id": sid}, exc))

    playing = {sid: row["appid"] for sid, row in players.items() if row["appid"]}
    presence = {}
    if playing:
        try:
            presence = api.steam_api_rich_presence(confs["Steam"]["api_key"], playing)
        except Exception as exc:
            logging.warning("ONLINE_STEAM_PRESENCE_FAILED: %s", type(exc).__name__)

    # A group may represent a server, party or match. Never group by title or count.
    groups = {}
    for sid, row in players.items():
        info = presence.get(sid, {})
        group = info.get("group")
        key = (row["appid"], group) if group else (sid,)
        row["detail"] = info.get("detail", "")
        groups.setdefault(key, []).append((row, info.get("size")))

    rows = []
    for members in groups.values():
        sizes = {size for _, size in members if size}
        size = next(iter(sizes)) if len(sizes) == 1 else None
        label = f"组内 {size} 人" if size and size >= len(members) else ""
        for index, (row, _) in enumerate(members):
            row["group_label"] = label
            row["group_span"] = len(members) if index == 0 else 0
            rows.append(row)
    return sorted(rows, key=lambda row: not (row["game"] or row["appid"]))


def _steam_text(rows):
    lines = [f"Steam 在线 {len(rows)} 人", "─────────────"]
    for row in rows:
        game = row["game"] or ("游戏中" if row["appid"] else "")
        if not game:
            lines.append(f"💤 {row['name']}  在线")
            continue
        label = row["group_label"]
        if row["group_span"] > 1:
            lines.append(f"🎮 {game}  ·  {label or '同组'}")
        if row["group_span"] == 1:
            line = f"🎮 {row['name']}  {game}" + (f"  ·  {label}" if label else "")
        else:
            line = f"   • {row['name']}"
        lines.append(line + (f"  {row['detail']}" if row["detail"] else ""))
    return "\n".join(lines)


def online_process(*, use_client=None, with_image=False):
    from glorybond.integrations.api import wzry_role_icon_url

    enabled = bool(player_client_config.get("enabled", False))
    use_client = enabled if use_client is None else bool(use_client and enabled)
    batch = _OnlineBatch()

    def process_user(realname):
        userid = userlist[realname]
        roleid = roleidlist[realname]
        params = {"reqtype": "profile", "userid": userid, "roleid": roleid}
        try:
            role = batch.query(_online_role, **params)
            if role is None or role["gameOnline"] == 0:
                return None, None, []
            player = {"name": role["roleName"], "job": role.get("shortRoleJobName", "")}
            if with_image:
                player["avatar"] = wzry_role_icon_url(role.get("roleIcon"))
            if role["gameOnline"] == 1:
                return player, None, []
        except Exception as error:
            return None, None, [_zfunc_call("_build_traversal_error", "online.profile", realname, params, error)]

        params["reqtype"] = "btlist"
        try:
            game = batch.query(_current_game, **params)
            if game is None:
                return player, None, []
            player["hero_id"] = game.get("heroId")
            player["hero"] = _zfunc_call("safe_hero_name", player["hero_id"])
            return player, game, []
        except Exception as error:
            params.update(roleName=player["name"], shortRoleJobName=player["job"])
            return player, None, [_zfunc_call("_build_traversal_error", "online.btlist", realname, params, error)]

    total_online_count = 0
    battle_groups = {}
    matches = []
    idle_users = []
    traversal_errors = []
    client_message, client_failed = "", False
    names = selected_players(userlist, 'online')
    workers = (1 if use_client else len(names)) + len(steam_userlist)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        future_to_user = {executor.submit(_client_online_report, names): ("client", "player_client")} if use_client else {
            executor.submit(process_user, realname): ("wzry", realname)
            for realname in names
        }
        steam_online_users = _steam_online(executor, with_image, traversal_errors)

        # All lookups are already running. Keep the configured order within a group.
        for future, (request_type, realname) in future_to_user.items():
            if request_type == "client":
                try:
                    result = future.result()
                    total_online_count = result["online_cnt"]
                    client_message = result["text"]
                    matches = result.get("matches", [])
                    idle_users = result.get("idle", [])
                except Exception as error:
                    from glorybond.integrations.api import player_client_error_info

                    client_failed = True
                    traversal_errors.append(_zfunc_call("_build_traversal_error", "online.player_client",
                        realname, {"operation": "friend_states"}, RuntimeError(str(player_client_error_info(error)))))
            elif request_type == "wzry":
                try:
                    result = future.result()
                except Exception as error:
                    traversal_errors.append(
                        _zfunc_call(
                            "_build_traversal_error",
                            "online.wzry_future",
                            realname,
                            {
                                "userid": userlist.get(realname),
                                "roleid": roleidlist.get(realname),
                            },
                            error,
                        )
                    )
                    continue
                player, game, errors = result
                traversal_errors.extend(errors)
                if player is None:
                    continue
                total_online_count += 1
                if game is not None:
                    key = game.get("battleId") or ("unknown", realname)
                    group = battle_groups.setdefault(key, {
                        "mode": game.get("mapName") or "游戏中", "duration": game.get("duration"), "players": []})
                    group["players"].append(player)
                else:
                    idle_users.append(player)

    message = ""
    if total_online_count or steam_online_users:
        if total_online_count and use_client:
            message += client_message
        elif total_online_count:
            message += f"在线 {total_online_count} 人\n─────────────\n"
            matches = list(battle_groups.values())
            for match in matches:
                duration = match["duration"]
                message += f"🎮 {match['mode']}" + (f"  {duration}min" if duration is not None else "") + "\n"
                for player in match["players"]:
                    message += f"   • {player['name']} {player['job']}  {player['hero']}\n"
                message += "\n"
            if idle_users:
                if battle_groups:
                    message += "─────────────\n"
                for user in idle_users:
                    message += f"💤 {user['name']}  {user['job']}\n"
        if steam_online_users:
            if total_online_count:
                message = message.rstrip("\n") + "\n\n"
            message += _steam_text(steam_online_users)
        message = message.rstrip("\n")
    else:
        message = "在线查询暂时失败" if client_failed or traversal_errors else "🐟🐟无人在线"

    if use_client:
        message += "\n\n只跟踪王者好友"

    reports = list(traversal_errors)
    if batch.warning:
        reports.insert(0, {"source": "online.camp_online", "name": "营地副号", "error": batch.warning})
    error_report = _zfunc_call(
        "format_traversal_error_report",
        "在线遍历",
        reports,
    )
    if not with_image:
        return message, error_report
    image_path = None
    if matches or idle_users or steam_online_users or not traversal_errors:
        try:
            image_path = _online_image(matches, idle_users, steam_online_users, friends_only=use_client,
                                       partial=bool(traversal_errors))
        except Exception as exc:
            logging.warning("ONLINE_IMAGE_FAILED: %s", type(exc).__name__)
    return {"text": message, "image_path": image_path, "error_report": error_report,
            "partial": bool(traversal_errors)}

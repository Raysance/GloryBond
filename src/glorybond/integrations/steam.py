"""Steam Web API adapters."""

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from glorybond.integrations.proxy import clash_request
from glorybond.time import monotonic_seconds


_APP_ICON_ROOT = "https://shared.fastly.steamstatic.com/community_assets/images/apps/"
_PLAYER_SUMMARIES_URL = "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/"
_EXCLUDED_PLAYTIME_APPIDS = frozenset({"431960"})  # Wallpaper Engine
_AVATAR_URL = re.compile(
    r"https://(?:avatars\.(?:(?:akamai|fastly|cloudflare)\.)?steamstatic\.com/"
    r"|(?:steamcdn-a\.akamaihd\.net|cdn\.(?:akamai|cloudflare)\.steamstatic\.com)"
    r"/steamcommunity/public/images/avatars/[0-9a-f]{2}/)"
    r"[0-9a-f]{40}(?:_full|_medium)?\.jpg"
)


def steam_playtime_excluded(appid):
    """Exclude non-game apps from every Steam playtime calculation."""
    return str(appid) in _EXCLUDED_PLAYTIME_APPIDS


def steam_app_icon_url(app_id, digest):
    """Both recent games and store items supply a public community icon hash."""
    if (re.fullmatch(r"[1-9][0-9]{0,9}", str(app_id)) and int(app_id) < 2**32
            and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{40}", digest)):
        return f"{_APP_ICON_ROOT}{app_id}/{digest}.jpg"
    return None


def steam_app_assets(app_ids):
    """Resolve public app metadata together, without a Steam key or player identifiers."""
    ids = {int(value) for value in app_ids if re.fullmatch(r"[1-9][0-9]{0,9}", str(value))
           and int(value) < 2**32}
    if not ids:
        return {}
    payload = {"ids": [{"appid": app_id} for app_id in sorted(ids)[:40]],
               "context": {"language": "schinese", "country_code": "CN"},
               "data_request": {"include_assets": True}}
    response = clash_request("GET", "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/",
                             params={"input_json": json.dumps(payload, separators=(",", ":"))}, timeout=4)
    response.raise_for_status()
    assets = {}
    for item in response.json().get("response", {}).get("store_items", []):
        app_id = item.get("appid")
        if type(app_id) is not int or app_id not in ids:
            continue
        digest = (item.get("assets") or {}).get("community_icon") or ""
        icon = steam_app_icon_url(app_id, digest)
        assets[str(app_id)] = {"name": item.get("name"), "icon": icon}
    return assets


def steam_avatar_url(player):
    """Prefer the largest public portrait supplied by GetPlayerSummaries."""
    for field in ("avatarfull", "avatarmedium", "avatar"):
        url = player.get(field)
        if isinstance(url, str) and _AVATAR_URL.fullmatch(url):
            return url
    return None


def steam_image_bytes(url, *, timeout=4):
    app_icon = url.startswith(_APP_ICON_ROOT) and re.fullmatch(
        r"[1-9][0-9]{0,9}/[0-9a-f]{40}\.jpg", url[len(_APP_ICON_ROOT):])
    if not app_icon and not _AVATAR_URL.fullmatch(url):
        raise ValueError("Invalid Steam image")
    response = clash_request("GET", url, timeout=min(timeout, 4), allow_redirects=False)
    response.raise_for_status()
    return response.content


def steam_api_owned_games(api_key, steam_id):
    """Read visible lifetime counters, including played free games; never infer zero."""
    try:
        response = clash_request("GET",
            "https://api.steampowered.com/IPlayerService/GetOwnedGames/v0001/",
            params={"key": api_key, "steamid": steam_id, "include_appinfo": 1,
                    "include_played_free_games": 1, "format": "json"}, timeout=20)
        response.raise_for_status()
        payload = response.json().get("response", {})
        count = payload.get("game_count")
        games = payload.get("games", [] if count == 0 else None)
        if type(count) is not int or count < 0 or not isinstance(games, list) or len(games) != count:
            raise ValueError("incomplete library")
        normalized = {}
        seen = set()
        for game in games:
            appid = game.get("appid")
            if type(appid) is not int or appid <= 0 or appid in seen:
                raise ValueError("invalid lifetime counter")
            seen.add(appid)
            if steam_playtime_excluded(appid):
                continue
            minutes = game.get("playtime_forever")
            if type(minutes) is not int or minutes < 0:
                raise ValueError("invalid lifetime counter")
            normalized[str(appid)] = {"name": str(game.get("name") or appid), "minutes": minutes}
        return normalized
    except Exception:
        # Transport errors can include the key-bearing request URL.
        raise RuntimeError("未取得完整的 Steam 游戏库与累计时长数据") from None


def steam_api_user_status(api_key, steam_id):
    params = {
        'key': api_key,
        'steamids': steam_id
    }

    response = clash_request("GET", _PLAYER_SUMMARIES_URL, params=params, timeout=20)
    data = response.json()

    players = data.get('response', {}).get('players', [])
    if players:
        player = players[0]
        return player
    return {}


def steam_player_names(api_key, steam_ids):
    """Return only public persona names matched to the requested Steam accounts."""
    ids = sorted({str(sid) for sid in steam_ids if re.fullmatch(r"[1-9][0-9]{0,19}", str(sid))})
    names = {}
    if not api_key:
        return names
    for start in range(0, len(ids), 100):
        batch = ids[start:start + 100]
        try:
            response = clash_request("GET", _PLAYER_SUMMARIES_URL, timeout=4,
                                     params={"key": api_key, "steamids": ",".join(batch)})
            response.raise_for_status()
            for player in response.json()["response"]["players"]:
                if not isinstance(player, dict):
                    continue
                sid = str(player.get("steamid"))
                name = player.get("personaname")
                if sid in batch and isinstance(name, str) and name.strip():
                    names[sid] = name.strip()
        except Exception as exc:
            # A failed batch must not drop playtime or log the key-bearing URL.
            logging.warning("STEAM_RANK_NAMES_FAILED: %s", type(exc).__name__)
    return names


_TOKEN_CACHE = {}
_TOKEN_LOCK = Lock()
_KV_PAIR = re.compile(r'\s*"([a-zA-Z0-9_:.-]{1,64})"\s+"((?:[^"\\]|\\.){0,512})"\s*')
_VARIABLE = re.compile(r"%([a-zA-Z0-9_:]+)%")
_TOKEN = re.compile(r"\{(#[a-zA-Z0-9_]+)\}")
_UNSAFE = re.compile(
    r"\[CQ:|://|www\.|(?:\d{1,3}\.){3}\d{1,3}|\d{12,}|[{}<>\x00-\x1f\u202a-\u202e\u2066-\u2069]", re.I)


def _rich_fields(raw):
    """Steam returns a single flat, quoted KeyValues block, not JSON."""
    if not isinstance(raw, str) or len(raw) > 16384:
        return {}
    fields = {}
    for line in raw.splitlines():
        match = _KV_PAIR.fullmatch(line)
        if match:
            name, value = match.groups()
            fields[name.lower()] = re.sub(r'\\(["\\])', r'\1', value).strip()
    return fields


def _presence_request(method, api_key, **params):
    response = clash_request("GET", f"https://api.steampowered.com/{method}/v1/",
                             params={"key": api_key, **params}, timeout=3, allow_redirects=False)
    response.raise_for_status()
    return response.json()["response"]


def _presence_tokens(api_key, appid):
    """Cache only public per-game translations, never account data or credentials."""
    with _TOKEN_LOCK:
        cached = _TOKEN_CACHE.get(appid)
        if cached and cached[0] > monotonic_seconds():
            return cached[1]
    try:
        data = _presence_request("ICommunityService/GetAppRichPresenceLocalization", api_key,
                                 appid=appid, language="schinese")
        if str(data.get("appid")) != appid:
            return {}
        languages = {entry["language"]: entry.get("tokens", []) for entry in data.get("token_lists", [])}
        tokens = {item["name"].lower(): item["value"]
                  for lang in ("english", "schinese") for item in languages.get(lang, [])
                  if isinstance(item.get("name"), str) and isinstance(item.get("value"), str)
                  and len(item["value"]) <= 512}
    except Exception as exc:
        logging.warning("ONLINE_STEAM_TRANSLATION_FAILED: %s", type(exc).__name__)
        return {}
    with _TOKEN_LOCK:
        if len(_TOKEN_CACHE) >= 64:
            _TOKEN_CACHE.pop(next(iter(_TOKEN_CACHE)))
        _TOKEN_CACHE[appid] = (monotonic_seconds() + 6 * 3600, tokens)
    return tokens


def _presence_text(fields, tokens):
    # Only game state may be substituted. Never expand connection or identity fields.
    def variable(match):
        key = match[1].lower()
        if key.removeprefix("game:") not in {
            "mode", "gamemode", "state", "gamestatus", "map", "mapname", "currentmap", "score",
            "qmmflags", "hero", "character", "act", "ascension", "dreadstreak", "level", "difficulty",
            "chapter", "round", "stage", "class", "region", "players", "maxplayers", "time", "phase",
        }:
            raise ValueError
        value = fields[key]
        if _UNSAFE.search(value) or "%" in value or len(value) > 80:
            raise ValueError
        return value

    # Resolve %variables% before {#dynamic_tokens}, with bounded recursive expansion.
    budget = 32

    def resolve(name, depth=0):
        nonlocal budget
        budget -= 1
        if depth > 6 or budget < 0:
            raise ValueError
        text = _VARIABLE.sub(variable, tokens[name.lower()])
        text = _TOKEN.sub(lambda m: resolve(m[1], depth + 1), text)
        if len(text) > 256 or _UNSAFE.search(text) or _VARIABLE.search(text):
            raise ValueError
        return text.strip()

    try:
        text = resolve(fields["steam_display"])
        if text:
            return text
    except (KeyError, ValueError):
        pass

    def plain(*keys):
        for key in keys:
            value = fields.get(key, "")
            if value and len(value) <= 96 and not value.startswith("#") and not _UNSAFE.search(value):
                return value
        return ""

    return plain("status") or " · ".join(filter(None, (
        plain("game:mode", "gamemode", "mode"), plain("game:map", "mapname", "map"),
        plain("game:score", "score"))))


def steam_api_rich_presence(api_key, playing):
    """Enrich visible, currently playing accounts only. A failed batch is optional."""
    ids = [sid for sid in playing if re.fullmatch(r"[1-9][0-9]{0,19}", sid)]
    found = {}
    for start in range(0, len(ids), 100):
        batch = ids[start:start + 100]
        try:
            data = _presence_request("IPlayerService/GetPlayerLinkDetails", api_key,
                                     input_json=json.dumps({"steamids": batch}, separators=(",", ":")))
            for account in data["accounts"]:
                if not isinstance(account, dict):
                    continue
                public, private = account.get("public_data"), account.get("private_data")
                if not isinstance(public, dict) or not isinstance(private, dict) or private.get("game_is_private"):
                    continue
                sid = str(public.get("steamid"))
                if sid not in batch or str(private.get("game_id")) != playing[sid]:
                    continue
                fields = _rich_fields(private.get("rich_presence_kv"))
                if fields:
                    found[sid] = fields
        except Exception as exc:
            # Transport exceptions can contain the full key-bearing request URL.
            logging.warning("ONLINE_STEAM_PRESENCE_FAILED: %s", type(exc).__name__)

    apps = {playing[sid] for sid, fields in found.items() if fields.get("steam_display", "").startswith("#")}
    translations = {}
    if apps:
        with ThreadPoolExecutor(max_workers=min(4, len(apps))) as pool:
            jobs = {app: pool.submit(_presence_tokens, api_key, app) for app in apps}
            translations = {app: job.result() for app, job in jobs.items()}
    results = {}
    for sid, fields in found.items():
        group = fields.get("steam_player_group", "")
        size = fields.get("steam_player_group_size", "")
        results[sid] = {
            "detail": _presence_text(fields, translations.get(playing[sid], {})),
            "group": group if group.lower() not in ("0", "-1", "none", "null") else "",
            "size": int(size) if re.fullmatch(r"[1-9][0-9]{0,5}", size) else None,
        }
    return results


def steam_api_recent_games(api_key, steam_id):
    """
    获取指定用户最近14天玩过的游戏及总时长
    :param api_key: 你的 Steam Web API Key
    :param steam_id: 目标用户的 64位 SteamID
    """
    url = "https://api.steampowered.com/IPlayerService/GetRecentlyPlayedGames/v0001/"
    params = {
        'key': api_key,
        'steamid': steam_id,
        'format': 'json'
    }

    try:
        response = clash_request("GET", url, params=params, timeout=20)
        response.raise_for_status()  # 检查 HTTP 状态码
        data = response.json()

        # 获取游戏列表
        games = data.get('response', {}).get('games', [])

        return [game for game in games if not steam_playtime_excluded(game.get("appid"))]

        # game_info = {
        #     'name': game.get('name'),
        #     'appid': game.get('appid'),
        #     'playtime_2weeks': game.get('playtime_2weeks'), # 最近两周时长（分钟）
        #     'playtime_forever': game.get('playtime_forever') # 历史总时长（分钟）
        # }


    except Exception as e:
        raise Exception("STEAM Exception: "+str(e))

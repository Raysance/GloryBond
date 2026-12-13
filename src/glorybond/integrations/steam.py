"""Steam Web API adapters."""

import json
import re

from glorybond.integrations.proxy import clash_request


_APP_ICON_ROOT = "https://shared.fastly.steamstatic.com/community_assets/images/apps/"
_AVATAR_URL = re.compile(
    r"https://(?:avatars\.(?:(?:akamai|fastly|cloudflare)\.)?steamstatic\.com/"
    r"|(?:steamcdn-a\.akamaihd\.net|cdn\.(?:akamai|cloudflare)\.steamstatic\.com)"
    r"/steamcommunity/public/images/avatars/[0-9a-f]{2}/)"
    r"[0-9a-f]{40}(?:_full|_medium)?\.jpg"
)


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
        icon = f"{_APP_ICON_ROOT}{app_id}/{digest}.jpg" if re.fullmatch(r"[0-9a-f]{40}", digest) else None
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
        for game in games:
            appid, minutes = game.get("appid"), game.get("playtime_forever")
            if (type(appid) is not int or appid <= 0 or type(minutes) is not int or minutes < 0
                    or str(appid) in normalized):
                raise ValueError("invalid lifetime counter")
            normalized[str(appid)] = {"name": str(game.get("name") or appid), "minutes": minutes}
        return normalized
    except Exception:
        # Transport errors can include the key-bearing request URL.
        raise RuntimeError("未取得完整的 Steam 游戏库与累计时长数据") from None


def steam_api_user_status(api_key, steam_id):
    url = "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/"
    params = {
        'key': api_key,
        'steamids': steam_id
    }

    response = clash_request("GET", url, params=params, timeout=20)
    data = response.json()

    players = data.get('response', {}).get('players', [])
    if players:
        player = players[0]
        return player
    return {}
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

        return games

        # game_info = {
        #     'name': game.get('name'),
        #     'appid': game.get('appid'),
        #     'playtime_2weeks': game.get('playtime_2weeks'), # 最近两周时长（分钟）
        #     'playtime_forever': game.get('playtime_forever') # 历史总时长（分钟）
        # }


    except Exception as e:
        raise Exception("STEAM Exception: "+str(e))

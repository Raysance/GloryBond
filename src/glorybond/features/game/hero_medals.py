"""Translate Camp's per-match lane badges without fetching their images."""

from collections import Counter
import logging
from urllib.parse import urlsplit

from glorybond.storage import database


# Verified V3 artwork in lane order: 对抗路、打野、中路、发育路、游走.
# V2 "silver" is also returned for both 顶级 and 铜牌.
_ICONS = {
    "顶级": ("5db4fef1bfc72dd2c5ae71b01ef3951b", "9eb904626303912a65d9b69bc8d88aa9",
           "4b4f396f8e6d18bdf8bf699b8c5d9be4", "926ba0111984464ad46e72dc93157fcd",
           "a8b5101bc81ae64cf96c67ed1ab21975"),
    "金牌": ("c30089b8daf9a4792f85c8a6d97a3e9c", "5142af35177e111837efbf85071f373b",
           "f63de8a7f98863ab3a34aada6bc4bd6f", "c717aab51e99a4bfa9c6d2e024e97512",
           "1147db2cd2a46031783a9a0fc34f7f3c"),
    "银牌": ("116bb42c52b7d83b9d80ac9dd9580607", "39d8211165f3730700fc6db10abd170e",
           "a2c96893471637e5cf5c0a1e2c9829f3", "7577421618c781e7a59b81904937a8a0",
           "977937945942799fd618773e5c378d3a"),
    "铜牌": ("e8602ae4b427f06dd1349438fbeab68f", "c8a09fe55b4614d0307a6161f32ae479",
           "029706c958a71f2aa5c187e2ef021430", "af6fd95b08fd1b58340b48374707262c",
           "3159d2f1733203167a9a3d5d3e4656ad"),
}
_BY_FILE = {f"{icon}.png": tier for tier, icons in _ICONS.items() for icon in icons}


def medal_from_url(url):
    """An explicit empty V3 field means no badge. Missing or new icons are unknown."""
    if url == "":
        return ""
    if not isinstance(url, str):
        return None
    try:
        filename = urlsplit(url.strip()).path.rsplit("/", 1)[-1]
    except ValueError:
        return None
    return _BY_FILE.get(filename.lower())


def battle_medal(game):
    if game.get("clientOnly") or game.get("Source") == "player_client":
        return None
    if "Medal" in game:
        value = game["Medal"]
        return value if isinstance(value, str) and (not value or value in _ICONS) else None
    return medal_from_url(game.get("evaluateUrlV3"))


def _sequence(value):
    text = str(value)
    if text.isascii() and text.isdecimal() and len(text) <= 19 and 0 < int(text) < 2**63:
        return int(text)
    return None


def history_medals(games, user_id, role_id, *, recent=()):
    """Match existing games only. Resolve pre-upgrade rows in one scoped archive read."""
    medals = [battle_medal(game) for game in games]
    missing = {}
    for index, game in enumerate(games):
        if medals[index] is None and game.get("Source") != "player_client":
            seq = _sequence(game.get("GameSeq"))
            if seq is not None:
                missing[index] = seq
    known = {}
    for game in recent:
        seq = _sequence(game.get("gameseq"))
        value = battle_medal(game)
        if seq and value is not None:
            known[seq] = value
    needed = set(missing.values()) - known.keys()
    if needed and role_id:
        try:
            urls = database.read_battle_evaluation_icons(user_id, role_id, sorted(needed))
        except Exception as error:
            logging.warning("HERO_MEDALS_UNAVAILABLE: %s", type(error).__name__)
        else:
            known.update((seq, medal_from_url(url)) for seq, url in urls.items())
    for index, seq in missing.items():
        medals[index] = known.get(seq)
    return medals


def medal_summary(medals):
    counts = Counter(medals)
    known = counts.total() - counts[None]
    if not known:
        return ""
    text = "  ".join(f"{tier}×{counts[tier]}" for tier in _ICONS)
    if counts[None]:
        text += f"（已知{known}/{counts.total()}场）"
    return text

"""王者玩家登记与角色匹配。"""
from contextvars import ContextVar
import re


FLAGS = ("daily_export", "ranking", "online", "ai_chat", "personal_report")
FIELDS = {"userlist": "user_id", "roleidlist": "role_id", "namenick": "nickname",
          "nameref": "aliases", "qid": "qq_id"}
# Propagates into asyncio.to_thread. Select batch members before dispatching workers.
ai_request = ContextVar("player_ai_request", default=False)


def load_players(static):
    return validate_players(static["players"])


def project_players(players):
    """Build lookup indexes from the single roster."""
    return {name: {key: row[field] for key, row in players.items() if row.get(field) is not None}
            for name, field in FIELDS.items()}


def _number(value, label):
    if not re.fullmatch(r"[0-9]{1,19}", str(value)) or not 0 < int(value) < 2**63:
        raise ValueError(f"{label}应为正整数")
    return int(value)


def validate_players(rows):
    """Normalize admin input without JS number rounding or implicit truthiness."""
    if not isinstance(rows, dict):
        raise ValueError("名单格式错误")
    result, pairs, nicknames = {}, set(), set()
    for key, row in rows.items():
        if not isinstance(key, str) or not re.fullmatch(r"[\w.-]{1,64}", key):
            raise ValueError("玩家键只能包含文字、数字、下划线、点或短横线")
        if not isinstance(row, dict) or any(type(row.get(flag)) is not bool for flag in FLAGS):
            raise ValueError(f"{key} 需要完整的五个开关")
        nickname, aliases = row.get("nickname"), row.get("aliases", [])
        if not isinstance(nickname, str) or not nickname.strip() or len(nickname) > 80:
            raise ValueError(f"{key} 需要填写昵称，最多 80 字")
        label = nickname.strip().casefold()
        if label in nicknames:
            raise ValueError(f"昵称「{nickname.strip()}」已被使用，请换一个昵称")
        nicknames.add(label)
        if not isinstance(aliases, list) or not all(isinstance(a, str) and 0 < len(a.strip()) <= 80 for a in aliases):
            raise ValueError(f"{key} 别名格式有误")
        pair = (_number(row.get("user_id"), "营地 ID"), _number(row.get("role_id"), "角色 ID"))
        if pair in pairs:
            raise ValueError(f"{key} 的营地 ID 和角色 ID 组合已被登记")
        pairs.add(pair)
        qq = row.get("qq_id")
        result[key] = dict(user_id=pair[0], role_id=pair[1], nickname=nickname.strip(),
                           aliases=list(aliases),
                           qq_id=None if qq in (None, "") else _number(qq, "QQ 号"),
                           **{flag: row[flag] for flag in FLAGS})
    return result


def member_resolver(users, roles, visible):
    """A partial ID is usable only if unique across *all* registered roles."""
    def identifier(value):
        return None if str(value) in ("", "0", "-1", "None") else str(value)

    index = {}
    for name in dict.fromkeys([*users, *roles]):
        uid, rid = identifier(users.get(name)), identifier(roles.get(name))
        for pair in {(uid, rid), (uid, None), (None, rid)} - {(None, None)}:
            index[pair] = name if pair not in index and visible(name) else None

    def resolve(info):
        return index.get((identifier(info.get("userId")), identifier(info.get("roleId"))))

    return resolve

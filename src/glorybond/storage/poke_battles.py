"""Delivered battles available for one poke, scoped to the QQ conversation."""
import hashlib
import json
import re

PENDING_SECONDS = 30 * 60
COOLDOWN_SECONDS = 30
RECEIPT_SECONDS = 86400
_PREFIX = "hok:poke:battle:"


def _db():
    from glorybond import runtime
    return runtime.redis_deamon


def normalize_reference(reference):
    """Keep only detail parameters, including signed saved-game/relay IDs."""
    fields = ("gameSvrId", "relaySvrId", "gameseq", "pvptype", "roleid")
    if not isinstance(reference, dict):
        raise ValueError("缺少戳一戳待分析对局")
    result = {}
    for field in fields:
        value = reference.get(field)
        empty_server = field in {"gameSvrId", "relaySvrId"} and value == ""
        if type(value) not in (str, int) or not (empty_server or re.fullmatch(r"-?[0-9]{1,30}", str(value))):
            raise ValueError("戳一戳待分析对局参数无效：" + field)
        result[field] = value
    if int(result["gameseq"]) == 0 or int(result["roleid"]) <= 0 or int(result["pvptype"]) < 0:
        raise ValueError("戳一戳待分析对局编号无效")
    if int(result["gameseq"]) > 0 and any(result[field] == "" for field in ("gameSvrId", "relaySvrId")):
        raise ValueError("戳一戳待分析对局缺少服务器编号")
    return result


def _scope_key(bot_id, channel, recipient_id):
    if channel not in {"group", "private"}:
        raise ValueError("Invalid poke channel")
    for value in (bot_id, recipient_id):
        if type(value) not in (str, int) or not re.fullmatch(r"[0-9]{1,20}", str(value)) or int(value) <= 0:
            raise ValueError("Invalid poke destination")
    scope = [str(int(bot_id)), channel, str(int(recipient_id))]
    return _PREFIX + hashlib.sha256(json.dumps(scope).encode()).hexdigest()


def record_sent(bot_id, channel, recipient_id, reference, message_id):
    """Activate only after a QQ receipt; duplicate callbacks cannot rearm it."""
    reference = normalize_reference(reference)
    if type(message_id) not in (str, int) or not re.fullmatch(r"-?[0-9]{1,20}", str(message_id)) or int(message_id) == 0:
        raise ValueError("Invalid QQ receipt")
    key = _scope_key(bot_id, channel, recipient_id)
    return bool(_db().eval("""
        if not redis.call('set', KEYS[2], '1', 'NX', 'EX', ARGV[3]) then return 0 end
        redis.call('set', KEYS[1], ARGV[1], 'EX', ARGV[2])
        return 1
        """, 2, key, key + ":receipt:" + str(int(message_id)),
        json.dumps(reference), PENDING_SECONDS, RECEIPT_SECONDS))


def claim(bot_id, channel, recipient_id):
    """Consume once and start the cooldown in the same Redis operation."""
    key = _scope_key(bot_id, channel, recipient_id)
    result = _db().eval("""
        local pending = redis.call('get', KEYS[1])
        if pending then
            redis.call('del', KEYS[1])
            redis.call('set', KEYS[2], '1', 'EX', ARGV[1])
            return {'battle', pending}
        end
        if redis.call('exists', KEYS[2]) == 1 then return {'cooldown'} end
        return {'none'}
        """, 2, key, key + ":cooldown", COOLDOWN_SECONDS)
    kind = result[0].decode() if isinstance(result[0], bytes) else result[0]
    if kind == "battle":
        return {"kind": kind, "reference": normalize_reference(json.loads(result[1]))}
    return {"kind": kind}

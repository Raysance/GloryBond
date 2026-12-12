"""Atomic, persistent consecutive-failure state for recurring notifications."""

_RECORD_OUTCOME = """
if ARGV[1] == 'success' then
    redis.call('DEL', KEYS[1])
    return {0, 0}
end
local count = redis.call('HINCRBY', KEYS[1], 'failures', 1)
if count >= tonumber(ARGV[2]) and redis.call('HSETNX', KEYS[1], 'notified', 1) == 1 then
    return {count, 1}
end
return {count, 0}
"""


def record_interval_outcome(scope, *, failed, threshold):
    from glorybond import runtime

    count, notify = runtime.redis_deamon.eval(
        _RECORD_OUTCOME, 1, "hok:interval_failures:" + scope,
        "failure" if failed else "success", threshold,
    )
    return int(count), bool(notify)


def claim_daily_preparation(delivery_id):
    """Lease preparation separately from the real QQ delivery receipt."""
    import uuid
    from glorybond import runtime

    token = uuid.uuid4().hex
    return token if runtime.redis_deamon.set(
        "hok:daily_preparation:" + delivery_id, token, nx=True, ex=600,
    ) else None


def finish_daily_preparation(delivery_id, token, status):
    from glorybond import runtime

    if status not in {"pending", "queued", "failed"}:
        raise ValueError("Invalid daily preparation status")
    return runtime.redis_deamon.eval(
        "if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end "
        "if ARGV[2] == 'pending' then return redis.call('DEL', KEYS[1]) end "
        "return redis.call('SET', KEYS[1], ARGV[2], 'EX', 604800)",
        1, "hok:daily_preparation:" + delivery_id, token, status,
    )

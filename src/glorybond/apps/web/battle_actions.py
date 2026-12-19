"""Shared delivery for the native battle list and detail buttons."""

import json
import time

BATTLE_LIKED_IDS_KEY = "hok:battle:liked_ids"
BATTLE_SHARE_QUEUE_KEY = "hok:queue:battle:share"
BATTLE_ANALYZE_QUEUE_KEY = "hok:queue:battle:analyze"


def battle_action(store, operation, params, *, special=False):
    """The caller must first authorize the exact game and perspective."""
    game = params["gameseq"]
    if operation == "like":
        if store.sismember(BATTLE_LIKED_IDS_KEY, game):
            store.srem(BATTLE_LIKED_IDS_KEY, game)
            message = "取消收藏成功"
        else:
            store.sadd(BATTLE_LIKED_IDS_KEY, game)
            message = "收藏成功"
    elif operation == "share":
        store.lpush(BATTLE_SHARE_QUEUE_KEY, json.dumps(params))
        message = "分享成功"
    elif operation == "analyze":
        task = {"game_params": dict(params, Special=special), "Special": special}
        store.lpush(BATTLE_ANALYZE_QUEUE_KEY, json.dumps(task))
        message = "分析底蕴中"
    else:
        raise ValueError("Unknown battle action")
    return {
        "success": True,
        "message": message,
        "data": {"battle_id": game, "timestamp": int(time.time())},
    }

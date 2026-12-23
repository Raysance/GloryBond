import json
import unittest
from unittest.mock import Mock, patch

from tools.debugger import import_project_module


ZFUNC = import_project_module("glorybond.features.facade")
ZAPI = import_project_module("glorybond.integrations.api")
VIDEO_API = ZAPI.BilibiliVideoAPI


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.sets = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    def get(self, key):
        return self.values.get(key)

    def delete(self, key):
        self.values.pop(key, None)
        return True

    def exists(self, key):
        return key in self.sets or key in self.values

    def sadd(self, key, *values):
        target = self.sets.setdefault(key, set())
        before = len(target)
        for value in values:
            target.add(str(value))
        return len(target) - before

    def sismember(self, key, value):
        return str(value) in self.sets.get(key, set())


class BiliVideoLookupTests(unittest.TestCase):
    def test_space_takes_priority_and_invalid_first_response_tries_second(self):
        rows = [
            {"bvid": "BV1111111111", "mid": 12, "created": 100},
            {"bvid": "BV2222222222", "mid": 12, "created": 200},
        ]
        with patch.object(VIDEO_API, "_request_json", side_effect=[
            {"data": {"list": {"vlist": []}, "page": {"count": 100}}},
            {"data": {"list": {"vlist": rows}}},
        ]), patch.object(VIDEO_API, "_wbi_sign", side_effect=lambda p: p), \
             patch.object(VIDEO_API, "search_users") as users:
            videos = VIDEO_API.search_videos_by_mid(12, up_name="测试", page_size=1)
        users.assert_not_called()
        self.assertEqual([v["bvid"] for v in videos], ["BV2222222222"])

    def test_explicit_zero_and_missing_lists_are_distinct(self):
        with patch.object(VIDEO_API, "_request_json") as fetch, \
             patch.object(VIDEO_API, "_wbi_sign", side_effect=lambda p: p), \
             patch.object(VIDEO_API, "search_videos", return_value=[]) as search:
            user = {"mid": "12", "videos": 0}
            fetch.return_value = {"data": {"list": {"vlist": []}, "page": {"count": 0}}}
            self.assertEqual(VIDEO_API.search_videos_by_mid(12, up_name="测试", matched_user=user), [])
            search.assert_not_called()
            fetch.return_value = {"data": {}}
            with self.assertRaises(ZAPI.BiliVideoError) as caught:
                VIDEO_API.search_videos_by_mid(12, up_name="测试", matched_user=user)
        self.assertEqual(caught.exception.code, "listing")

    def test_preview_metadata_deduplication_and_unusable_rows(self):
        row = {"aid": 100, "bvid": "BV1111111111", "title": "<em>测试</em>", "pubdate": 10, "pic": "//img"}
        response = {"data": {"result": [{"mid": 12, "uname": "测试", "res": [
            None, {}, row, row, dict(row, uid=34), dict(row, pubdate="invalid"),
        ]}]}}
        with patch.object(VIDEO_API, "_request_json", return_value=response), \
             patch.object(VIDEO_API, "_wbi_sign", side_effect=lambda p: p):
            account = VIDEO_API.search_users("测试")[0]
        self.assertEqual(account["recent_videos"], [{
            "up_mid": "12", "up_name": "测试", "aid": "100", "bvid": "BV1111111111",
            "title": "测试", "url": "https://www.bilibili.com/video/BV1111111111",
            "pubdate": 10, "pic": "//img",
        }])

    def test_keyword_results_still_require_the_saved_mid(self):
        other = {"mid": "34", "recent_videos": [{"bvid": "BV3333333333"}]}
        match = {"up_mid": "12", "bvid": "BV1111111111", "pubdate": 100}
        with patch.object(VIDEO_API, "_space_video_rows", side_effect=RuntimeError), \
             patch.object(VIDEO_API, "search_users", return_value=[other]), \
             patch.object(VIDEO_API, "search_videos", return_value=[dict(match, up_mid="34"), match]):
            self.assertEqual(VIDEO_API.search_videos_by_mid(12, up_name="测试", page_size=1), [match])


class BiliVideoSubscriptionTests(unittest.TestCase):
    def setUp(self):
        self.original_redis = ZFUNC.dmc.redis_deamon
        self.fake_redis = FakeRedis()
        ZFUNC.dmc.redis_deamon = self.fake_redis

    def tearDown(self):
        ZFUNC.dmc.redis_deamon = self.original_redis

    def test_subscription_reuses_matched_user_when_both_space_requests_fail(self):
        def request(path, *, params, **kwargs):
            if path.startswith("/x/space/"):
                raise RuntimeError("space unavailable")
            return {"data": {"result": [
                {"mid": 12, "uname": "热门游戏", "videos": 5000, "res": [
                    {"bvid": "BV1111111111", "pubdate": 100},
                    {"bvid": "BV2222222222", "pubdate": "200", "title": "新视频"},
                    {"bvid": "BV3333333333", "pubdate": 300, "mid": 34},
                ]},
            ]}}

        errors = []
        with patch.object(VIDEO_API, "_wbi_sign", side_effect=lambda p: p), \
             patch.object(VIDEO_API, "_request_json", side_effect=request) as fetch, \
             patch.object(ZFUNC, "bili_video_download_message", return_value="视频") as download:
            result = ZFUNC.bili_video_subscribe_user("10001", "热门游戏", on_error=errors.append)

        self.assertEqual([c.args[0] for c in fetch.call_args_list], [
            "/x/web-interface/wbi/search/type", "/x/space/arc/search", "/x/space/wbi/arc/search",
        ])
        self.assertEqual(errors, [])
        self.assertIn("订阅成功", result[0])
        self.assertEqual(result[1], "视频")
        download.assert_called_once_with("BV2222222222", subscription=True)
        self.assertEqual(ZFUNC._bili_video_get_subscriptions()["10001"][0]["up_mid"], "12")
        self.assertEqual(self.fake_redis.sets["hok:bili:seen:12"], {"BV1111111111", "BV2222222222"})

    def test_latest_and_polls_match_saved_mid_and_only_push_once(self):
        ZFUNC._bili_video_save_subscriptions({"10001": [{"up_mid": "12", "up_name": "同名"}]})
        self.fake_redis.sadd("hok:bili:seen:12", "BV1111111111")
        response = {"data": {"result": [
            {"mid": 34, "uname": "同名", "res": [{"bvid": "BV3333333333", "pubdate": 300}]},
            {"mid": 12, "uname": "同名", "res": [
                {"bvid": "BV1111111111", "pubdate": 100},
                {"bvid": "BV2222222222", "pubdate": 200},
            ]},
        ]}}
        with patch.object(ZFUNC.dmc, "BiliVideoPushEnabled", True, create=True), \
             patch.object(ZAPI, "bilibili_get_user_card", return_value={}), \
             patch.object(VIDEO_API, "_space_video_rows", side_effect=RuntimeError), \
             patch.object(VIDEO_API, "_wbi_sign", side_effect=lambda p: p), \
             patch.object(VIDEO_API, "_request_json", return_value=response), \
             patch.object(ZFUNC, "bili_video_download_message", return_value="视频") as download, \
             patch.object(ZFUNC, "_bili_video_send_group_message", return_value=True) as send:
            self.assertEqual(ZFUNC.bili_video_latest_for_user("10001"), "视频")
            self.assertEqual(ZFUNC.bili_video_check_and_push()["pushed"], 1)
            self.assertEqual(ZFUNC.bili_video_check_and_push()["pushed"], 0)
        self.assertEqual([c.args[0] for c in download.call_args_list], ["BV2222222222"] * 2)
        send.assert_called_once()
        self.assertEqual(self.fake_redis.sets["hok:bili:seen:12"], {"BV1111111111", "BV2222222222"})

    def test_keyword_miss_is_not_an_empty_account_or_a_saved_subscription(self):
        error = Mock()
        with patch.object(VIDEO_API, "search_users", return_value=[{"mid": "12", "name": "热门", "videos": 100}]), \
             patch.object(VIDEO_API, "_space_video_rows", side_effect=RuntimeError), \
             patch.object(VIDEO_API, "search_videos", return_value=[
                 {"up_mid": "34", "bvid": "BV1111111111", "pubdate": 100},
             ]) as search:
            reply = ZFUNC.bili_video_subscribe_user("10001", "热门", on_error=error)
        self.assertIn("订阅未保存", reply)
        self.assertIn("稍后重试", reply)
        self.assertNotIn("未找到", reply)
        self.assertEqual(search.call_count, 7)
        self.assertEqual(error.call_args.args[0].code, "listing")
        self.assertEqual(ZFUNC._bili_video_get_subscriptions(), {})
        self.assertEqual(self.fake_redis.sets, {})

    def test_failed_lookup_preserves_seen_and_does_not_block_next_up(self):
        ZFUNC._bili_video_save_subscriptions({"10001": [
            {"up_mid": "12", "up_name": "一号"}, {"up_mid": "34", "up_name": "二号"},
        ]})
        self.fake_redis.sadd("hok:bili:seen:12", "BVold")
        self.fake_redis.sadd("hok:bili:seen:34", "BVold")
        errors = []
        with patch.object(ZFUNC.dmc, "BiliVideoPushEnabled", True, create=True), \
             patch.object(ZAPI, "bilibili_get_user_card", return_value={}), \
             patch.object(ZAPI, "bilibili_search_videos_by_mid", side_effect=[
                 ZAPI.BiliVideoError("listing"), [{"bvid": "BVnew", "pubdate": 200}],
             ]), \
             patch.object(ZFUNC, "bili_video_download_message", return_value="视频"), \
             patch.object(ZFUNC, "_bili_video_send_group_message", return_value=True):
            result = ZFUNC.bili_video_check_and_push(on_error=errors.append)
        self.assertEqual([e.code for e in errors], ["listing"])
        self.assertEqual(result["pushed"], 1)
        self.assertEqual(self.fake_redis.sets["hok:bili:seen:12"], {"BVold"})
        self.assertEqual(self.fake_redis.sets["hok:bili:seen:34"], {"BVold", "BVnew"})

    def test_subscriptions_do_not_fallback_to_dynamic_variable(self):
        ZFUNC.dmc.BiliVideoUserSubscriptions = {
            "10001": {"up_mid": "517327498", "up_name": "旧文件订阅", "subscribed_at": ""}
        }

        self.assertEqual(ZFUNC._bili_video_get_subscriptions(), {})

    def test_unsubscribe_one_of_multiple_subscriptions_persists_the_rest(self):
        ZFUNC._bili_video_save_subscriptions(
            {
                "10001": [
                    {"up_mid": "1", "up_name": "一号", "query": "一号"},
                    {"up_mid": "2", "up_name": "二号", "query": "二号"},
                ]
            }
        )

        result = ZFUNC.bili_video_unsubscribe_user("10001", "1")

        self.assertEqual(result, "已取消订阅：一号(1)")
        remaining = ZFUNC._bili_video_get_subscriptions()["10001"]
        self.assertEqual([item["up_mid"] for item in remaining], ["2"])

    def test_push_workflow_uses_zfunc_state_and_marks_video_seen(self):
        originals = {
            "card": ZAPI.bilibili_get_user_card,
            "videos": ZAPI.bilibili_search_videos_by_mid,
            "send": ZFUNC._bili_video_send_group_message,
            "download": ZFUNC.bili_video_download_message,
            "enabled": getattr(ZFUNC.dmc, "BiliVideoPushEnabled", None),
            "web_service": ZFUNC.confs.get("WebService"),
        }
        sent = []
        ZFUNC.dmc.BiliVideoPushEnabled = True
        ZFUNC.confs["WebService"] = {"server_domain": "example.com"}
        ZFUNC._bili_video_save_subscriptions(
            {
                "10001": [
                    {
                        "up_mid": "123",
                        "up_name": "测试UP",
                        "query": "测试UP",
                        "subscribed_at": "",
                    }
                ]
            }
        )
        self.fake_redis.sadd("hok:bili:seen:123", "BVold")
        ZAPI.bilibili_get_user_card = lambda mid: {"name": "测试UP"}
        ZAPI.bilibili_search_videos_by_mid = lambda *args, **kwargs: [
            {
                "aid": "99",
                "bvid": "BVnew",
                "title": "新视频",
                "pubdate": 2,
                "pic": "",
                "up_mid": "123",
            }
        ]
        ZFUNC.bili_video_download_message = lambda reference, **kwargs: "[CQ:video,file=file:///tmp/test.mp4]"
        ZFUNC._bili_video_send_group_message = lambda message, **kwargs: sent.append(message) or 1
        try:
            result = ZFUNC.bili_video_check_and_push(debug=True)
        finally:
            ZAPI.bilibili_get_user_card = originals["card"]
            ZAPI.bilibili_search_videos_by_mid = originals["videos"]
            ZFUNC._bili_video_send_group_message = originals["send"]
            ZFUNC.bili_video_download_message = originals["download"]
            if originals["enabled"] is None:
                delattr(ZFUNC.dmc, "BiliVideoPushEnabled")
            else:
                ZFUNC.dmc.BiliVideoPushEnabled = originals["enabled"]
            if originals["web_service"] is None:
                ZFUNC.confs.pop("WebService", None)
            else:
                ZFUNC.confs["WebService"] = originals["web_service"]

        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["pushed"], 1)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0], "[CQ:video,file=file:///tmp/test.mp4]")
        self.assertTrue(self.fake_redis.sismember("hok:bili:seen:123", "BVnew"))
        self.assertNotIn("hok:lock:bili:video_push", self.fake_redis.values)

class RuntimeStateRedisTests(unittest.TestCase):
    def setUp(self):
        self.original_redis = ZFUNC.dmc.redis_deamon
        self.fake_redis = FakeRedis()
        ZFUNC.dmc.redis_deamon = self.fake_redis

    def tearDown(self):
        ZFUNC.dmc.redis_deamon = self.original_redis

    def test_battle_visibility_disabled_qids_are_stored_in_redis(self):
        ZFUNC.save_battle_invisible_disabled_qids(["10002", "10001", "10001"])

        self.assertEqual(
            json.loads(self.fake_redis.get("hok:battle:invisible_disabled_qids")),
            ["10001", "10002"],
        )
        self.assertEqual(
            ZFUNC.get_battle_invisible_disabled_qids(),
            ["10001", "10002"],
        )

    def test_battle_visibility_does_not_fallback_to_dynamic_variable(self):
        ZFUNC.dmc.BattleInvisibleDisabledQids = ["10001"]

        self.assertEqual(ZFUNC.get_battle_invisible_disabled_qids(), [])


if __name__ == "__main__":
    unittest.main()

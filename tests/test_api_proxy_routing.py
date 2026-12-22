import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools.debugger import import_project_module


PROXY = import_project_module("glorybond.integrations.proxy")
STEAM = import_project_module("glorybond.integrations.steam")
AI = import_project_module("glorybond.integrations.ai")


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload

    def raise_for_status(self):
        return None


class FakeSession:
    def __init__(self, responses, calls):
        self.responses = responses
        self.calls = calls
        self.trust_env = True
        self.proxies = {}
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.closed = True

    def request(self, method, url, **kwargs):
        self.calls.append({
            "method": method,
            "url": url,
            "kwargs": kwargs,
            "trust_env": self.trust_env,
            "proxies": dict(self.proxies),
        })
        return self.responses.pop(0)


class ClashProxyRoutingTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.sessions = []
        self.responses = []

        def session_factory():
            session = FakeSession(self.responses, self.calls)
            self.sessions.append(session)
            return session

        self.session_patch = patch.object(PROXY.requests, "Session", side_effect=session_factory)
        self.proxy_patch = patch.object(PROXY, "clash_proxy_url", "http://127.0.0.1:7890")
        self.session_patch.start()
        self.proxy_patch.start()
        self.addCleanup(self.session_patch.stop)
        self.addCleanup(self.proxy_patch.stop)

    def assert_clash_call(self, call):
        self.assertFalse(call["trust_env"])
        self.assertEqual(call["proxies"], {
            "http": "http://127.0.0.1:7890",
            "https": "http://127.0.0.1:7890",
        })

    def test_steam_status_and_recent_games_use_clash(self):
        self.responses.extend([
            FakeResponse({"response": {"players": [{"personaname": "Tester"}]}}),
            FakeResponse({"response": {"games": [{"appid": 1}]}}),
        ])

        self.assertEqual(STEAM.steam_api_user_status("key", "steam-1")["personaname"], "Tester")
        self.assertEqual(STEAM.steam_api_recent_games("key", "steam-1"), [{"appid": 1}])

        self.assertEqual([call["method"] for call in self.calls], ["GET", "GET"])
        self.assertTrue(all(session.closed for session in self.sessions))
        for call in self.calls:
            self.assert_clash_call(call)

    def test_steam_names_are_batched_by_id_and_partial_failures_keep_known_names(self):
        self.responses.append(FakeResponse({"response": {"players": [
            {"steamid": "102", "personaname": " Another "},
            {"steamid": "101", "personaname": "First"},
            {"steamid": "103", "personaname": " "},
            {"steamid": "200", "personaname": "Not in this batch"},
        ]}}))
        self.responses.append(SimpleNamespace(raise_for_status=Mock(side_effect=TimeoutError("test-secret"))))
        ids = [str(i) for i in range(100, 201)] + ["101", "bad", "201,202"]
        with self.assertLogs(level="WARNING") as warnings:
            names = STEAM.steam_player_names("test-secret", ids)
        self.assertEqual(names, {"101": "First", "102": "Another"})
        self.assertNotIn("test-secret", str(warnings.output))
        self.assertEqual(len(self.calls), 2)
        for call, count in zip(self.calls, (100, 1)):
            self.assert_clash_call(call)
            self.assertEqual(len(call["kwargs"]["params"]["steamids"].split(",")), count)
        self.assertEqual(STEAM.steam_player_names("key", []), {})
        self.assertEqual(len(self.calls), 2)

    def test_steam_avatars_use_the_best_available_public_image_and_never_follow_redirects(self):
        digest = "a" * 40
        full = f"https://avatars.fastly.steamstatic.com/{digest}_full.jpg"
        medium = f"https://steamcdn-a.akamaihd.net/steamcommunity/public/images/avatars/aa/{digest}_medium.jpg"
        small = f"https://avatars.steamstatic.com/{digest}.jpg"
        player = {"avatar": small, "avatarmedium": medium, "avatarfull": full}
        for field in ("avatarfull", "avatarmedium", "avatar"):
            url = STEAM.steam_avatar_url(player)
            self.assertEqual(url, player.pop(field))
            response = FakeResponse({})
            response.content = b"image"
            self.responses.append(response)
            self.assertEqual(STEAM.steam_image_bytes(url), b"image")
            self.assert_clash_call(self.calls[-1])
            self.assertFalse(self.calls[-1]["kwargs"]["allow_redirects"])
        for url in (full + "?key=secret", full.replace(".com/", ".com@localhost/"),
                    full.replace(".com/", ".com.invalid/"), full.replace(digest, "not-a-hash")):
            self.assertIsNone(STEAM.steam_avatar_url({"avatarfull": url}))
            with self.assertRaises(ValueError):
                STEAM.steam_image_bytes(url)
        self.assertEqual(len(self.calls), 3)

    def test_steam_daily_library_uses_same_explicit_proxy(self):
        self.responses.append(FakeResponse({"response": {"game_count": 0}}))
        self.assertEqual(STEAM.steam_api_owned_games("key", "steam-1"), {})
        self.assert_clash_call(self.calls[0])
        self.assertEqual(self.calls[0]["kwargs"]["params"]["include_played_free_games"], 1)

    def test_steam_app_icons_use_only_public_app_ids_and_the_fixed_cdn(self):
        digest = "a" * 40
        self.responses.append(FakeResponse({"response": {"store_items": [
            {"appid": 11, "name": "Game", "assets": {"community_icon": digest}},
            {"appid": 12, "name": "No icon", "assets": {"community_icon": "../bad"}},
            {"appid": 13, "name": "Other", "assets": {"community_icon": digest}},
        ]}}))
        icon = FakeResponse({})
        icon.content = b"pixels"
        self.responses.append(icon)
        self.assertEqual(STEAM.steam_app_assets(["0", "76561198000000000", "../1"]), {})
        assets = STEAM.steam_app_assets(["12", "11", "11", "invalid"])
        self.assertEqual(set(assets), {"11", "12"})
        self.assertIsNone(assets["12"]["icon"])
        params = self.calls[0]["kwargs"]["params"]
        self.assertEqual(set(params), {"input_json"})
        self.assertEqual(json.loads(params["input_json"])["ids"], [{"appid": 11}, {"appid": 12}])
        self.assertEqual(STEAM.steam_image_bytes(assets["11"]["icon"]), b"pixels")
        self.assertFalse(self.calls[1]["kwargs"]["allow_redirects"])
        with self.assertRaises(ValueError):
            STEAM.steam_image_bytes("https://other.invalid/image.jpg")
        self.assertEqual(len(self.calls), 2)
        for call in self.calls:
            self.assert_clash_call(call)

    def test_apimart_submit_and_poll_use_clash(self):
        self.responses.extend([
            FakeResponse({"code": 200, "data": [{"task_id": "task-1"}]}),
            FakeResponse({"code": 200, "data": {
                "status": "completed",
                "result": {"images": [{"url": ["https://example.test/result.png"]}]},
            }}),
        ])

        with patch.dict(AI.confs, {"QQBot": {"apimart_key": "test-key"}}), \
                patch.object(AI.dmc, "EmojiImageModel", "test-model"):
            result = AI.apimart_images_generate(
                prompt="test", reference_image_url="", size="1:1", resolution="1k",
                task_timeout_seconds=2, task_poll_interval_seconds=1,
            )

        self.assertEqual(result["url"], "https://example.test/result.png")
        self.assertEqual([call["method"] for call in self.calls], ["POST", "GET"])
        self.assertTrue(all(session.closed for session in self.sessions))
        for call in self.calls:
            self.assert_clash_call(call)

    def test_image_poll_timeout_keeps_unknown_outcome_without_resubmission(self):
        self.responses.extend([
            FakeResponse({"code": 200, "data": [{"task_id": "task-1"}]}),
            FakeResponse({"code": 200, "data": {"status": "processing"}}),
        ])
        with patch.dict(AI.confs, {"QQBot": {"apimart_key": "test-key"}}), \
                patch.object(AI, "sleep_seconds"), \
                self.assertRaisesRegex(TimeoutError, "result unknown"):
            AI.apimart_images_generate(prompt="test", reference_image_url="", size="1:1",
                                      resolution="1K", task_timeout_seconds=2, task_poll_interval_seconds=2)
        self.assertEqual([call["method"] for call in self.calls], ["POST", "GET"])

    def test_missing_clash_proxy_refuses_request(self):
        with patch.object(PROXY, "clash_proxy_url", ""):
            with self.assertRaisesRegex(ValueError, "Clash proxy configuration missing"):
                PROXY.clash_request("GET", "https://example.test")

        self.assertEqual(self.calls, [])
        self.assertEqual(self.sessions, [])

    def test_direct_request_disables_environment_and_has_no_proxy(self):
        self.responses.append(FakeResponse({"ok": True}))

        result = PROXY.direct_request("POST", "https://example.test", json={"query": "test"})

        self.assertEqual(result.json(), {"ok": True})
        self.assertFalse(self.calls[0]["trust_env"])
        self.assertEqual(self.calls[0]["proxies"], {})
        self.assertTrue(self.sessions[0].closed)


if __name__ == "__main__":
    unittest.main()

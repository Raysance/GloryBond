"""Bot and Web delegate to a reusable SDK client without owning wire protocols."""
import ast
from concurrent.futures import ThreadPoolExecutor
import importlib
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import Mock, patch

from glorybond.integrations import camp


class CampBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.old = camp._client
        self.old_path = camp._client_path
        self.addCleanup(setattr, camp, "_client_path", self.old_path)
        camp._client = None
        self.addCleanup(setattr, camp, "_client", self.old)
        self.client = Mock()
        factory = patch.object(camp, "CampClient", return_value=self.client)
        self.factory = factory.start()
        self.addCleanup(factory.stop)

    def test_all_old_call_names_route_to_named_sdk_operations(self):
        mapping = {"btlist": "get_battle_list", "btlist_url": "get_battle_list",
                   "btldetail": "get_battle_detail", "profile": "get_player_profile",
                   "season": "get_current_season", "heropower": "get_hero_power",
                   "allhero": "get_heroes", "herostatistics": "get_hero_statistics",
                   "heroranklist": "get_hero_rankings", "honorranklist": "get_honor_rankings",
                   "watchbattle": "get_watch_battle_info"}
        for name, method in mapping.items():
            with self.subTest(name=name):
                getattr(self.client, method).return_value = {"result": name}
                self.assertEqual(camp.query("/private/camp.json", name, userid=1001, roleid=42), {"result": name})
        self.factory.assert_called_once_with(state_file=Path("/private/camp.json"), timeout=30, trust_env=False)
        self.assertEqual(self.client.reload_session.call_count, len(mapping)-1)

    def test_hot_reload_and_cursor_keep_same_instance(self):
        camp.query("/private/camp.json", "btlist", userid=1001, roleid=42, last_time="1700000000")
        camp.query("/private/camp.json", "btlist_url", userid=1001, roleid=42, last_time="1700000010")
        self.factory.assert_called_once()
        self.client.reload_session.assert_called_once_with()
        self.client.get_battle_list.assert_called_with(1001, 42, last_time="1700000010")

    def test_failure_is_not_retried_and_public_close_is_used(self):
        self.client.get_current_season.side_effect = TimeoutError("offline")
        with self.assertRaises(TimeoutError):
            camp.query("/private/camp.json", "season", roleid=42)
        self.client.get_current_season.assert_called_once_with(42)
        camp.close()
        self.client.close.assert_called_once()
        self.assertIsNone(camp._client)

    def test_analysis_reuses_regular_query_client_and_detail_player_id(self):
        camp.query("/private/camp.json", "btlist", userid=1001, roleid=42)
        payload = {"reportData": {"unknown": None}, "newGameReport": 0}
        self.client.get_battle_analysis.return_value = payload
        self.assertIs(camp.get_battle_analysis("/private/camp.json", player_id="detail-player",
            game_seq="00099", game_server_id=7, relay_server_id="relay"), payload)
        self.factory.assert_called_once()
        self.client.reload_session.assert_called_once_with()
        self.client.get_battle_analysis.assert_called_once_with("detail-player", "00099", 7, "relay")

    def test_secondary_checks_cached_session_and_distinct_identity_before_network(self):
        pool = camp.OnlinePool()
        self.addCleanup(pool.close)
        with patch.object(camp, "wait_camp_online_turn", return_value=True):
            for present, same in ((False, False), (True, True), (True, None)):
                self.client.login_status.return_value = {"has_session": present}
                self.client.same_account_as.return_value = same
                stopped = threading.Event()
                with self.assertRaises(camp.CampError):
                    pool.query("/private", stopped, reqtype="profile", userid=1, roleid=2)
                self.assertTrue(stopped.is_set())
            with self.assertRaises(ValueError):
                pool.query("/private", threading.Event(), reqtype="season", userid=1, roleid=2)
        self.client.login_status.assert_called_with(remote=False)
        self.client.get_player_profile.assert_not_called()
        self.client.get_battle_list.assert_not_called()
        self.client.same_account_as.assert_called_with(camp.session_path("/private"))
        self.assertEqual(self.factory.call_args.kwargs["state_file"], camp.session_path("/private", online=True))

    def test_secondary_parallel_reads_share_one_rate_limit_and_never_borrow_primary(self):
        from glorybond import runtime

        class ClockRedis:
            deadline = 0
            def __init__(self):
                self.reservations = []

            def set(self, key, value, *, nx, px):
                self.args = (key, nx, px)
                now = time.monotonic()
                if now < self.deadline:
                    return False
                self.reservations.append(now)
                self.deadline = now + px / 1000
                return True

            def pttl(self, key):
                return int((self.deadline-time.monotonic())*1000)

        redis = ClockRedis()
        clients = []
        overlap = threading.Event()

        def read(user, role):
            if len(redis.reservations) == 1:
                self.assertTrue(overlap.wait(2), "The first read blocked the next dispatch")
            else:
                overlap.set()
            return user

        def new_client(**options):
            client = Mock()
            clients.append(client)
            client.login_status.return_value = {"has_session": True}
            client.same_account_as.return_value = False
            client.get_player_profile.side_effect = client.get_battle_list.side_effect = read
            return client

        self.factory.side_effect = new_client
        pool = camp.OnlinePool()
        with patch.object(runtime, "redis_deamon", redis), ThreadPoolExecutor(max_workers=5) as executor:
            tasks = [executor.submit(pool.query, "/private", threading.Event(),
                                     reqtype="profile" if n % 2 else "btlist", userid=n, roleid=n+1)
                     for n in range(5)]
            self.assertEqual([task.result(timeout=5) for task in tasks], list(range(5)))
        self.assertIsNone(camp._client)
        self.assertEqual(redis.args, ("hok:camp:online:next", True, 334))
        self.assertEqual(len(redis.reservations), 5)
        for start, fourth in zip(redis.reservations, redis.reservations[3:]):
            self.assertGreaterEqual(fourth - start, 1.0)
        self.assertEqual(len(clients), 3)
        self.assertEqual(sum(c.reload_session.call_count for c in clients), 2)
        pool.close()
        for client in clients:
            client.close.assert_called_once_with()

    def test_wire_protocols_and_crypto_have_no_host_copies(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("src/glorybond/integrations/wzry.py", "src/glorybond/apps/web/utils.py", "src/glorybond/integrations/camp.py"):
            text = (root/name).read_text()
            for literal in ("kohcamp.qq.com", "kohsocialapp.qq.com", "encodeParam", "decrypt_game_data"):
                self.assertNotIn(literal, text, name)
        for name in ("src/glorybond/rendering/endecoder.py", "tools/maintenance/web/endecoder.py"):
            self.assertFalse((root/name).exists())
        source = (root/"src/glorybond/accounts/providers.py").read_text()
        tree = ast.parse(source)
        provider = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Camp")
        segment = ast.get_source_segment(source, provider)
        for private in ("._post", "._qr", "._state", ".http", "export_session", "session_from_config", "HOK_CAMP_SESSION_JSON"):
            self.assertNotIn(private, segment)


if __name__ == "__main__":
    unittest.main()

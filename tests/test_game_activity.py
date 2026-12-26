from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from tools.debugger import import_project_module


GAME_ACTIVITY = import_project_module("glorybond.features.game.game_activity")
GEN_GAMETIME = import_project_module("glorybond.rendering.gen_gametime_table")
ZAPI = import_project_module("glorybond.integrations.api")
ZFUNC = import_project_module("glorybond.features.facade")


class GameActivityTests(unittest.TestCase):
    def setUp(self):
        self.originals = {
            "userlist": ZFUNC.userlist,
            "steam_userlist": ZFUNC.steam_userlist,
            "namenick": ZFUNC.namenick,
            "sameuser": getattr(ZFUNC, "sameuser", {}),
            "confs": ZFUNC.confs,
            "fetch": ZFUNC.fetch_history,
            "steam": ZAPI.steam_api_recent_games,
            "gen": GEN_GAMETIME.gen,
        }
        ZFUNC.userlist = {"alice": 1001}
        ZFUNC.steam_userlist = {"alice": "steam-1"}
        ZFUNC.namenick = {"alice": "Alice"}
        ZFUNC.sameuser = {}
        ZFUNC.confs = {"Steam": {"api_key": "test-key"}}

    def tearDown(self):
        ZFUNC.userlist = self.originals["userlist"]
        ZFUNC.steam_userlist = self.originals["steam_userlist"]
        ZFUNC.namenick = self.originals["namenick"]
        ZFUNC.sameuser = self.originals["sameuser"]
        ZFUNC.confs = self.originals["confs"]
        ZFUNC.fetch_history = self.originals["fetch"]
        ZAPI.steam_api_recent_games = self.originals["steam"]
        GEN_GAMETIME.gen = self.originals["gen"]

    def test_recent_summary_combines_hok_and_steam_hours(self):
        ZFUNC.fetch_history = lambda **kwargs: (
            {
                "alice": [
                    {"Duration_Second": 3600},
                    {"Duration_Second": 1800},
                ]
            },
            1,
        )
        ZAPI.steam_api_recent_games = lambda api_key, steam_id: [
            {"name": "Game A", "playtime_2weeks": 90}
        ]

        result = ZFUNC.recentgames_process("alice")

        self.assertIn("🎮 Alice 最近2周的游戏时长", result)
        self.assertIn("👑 王者荣耀: 1.5h", result)
        self.assertIn("♨️ Game A: 1.5h", result)
        self.assertIn("📊 总计时长：3.0h", result)
        self.assertIn("📈 占所有玩家总时长：100.0%", result)

    def test_recent_share_includes_hok_and_steam_only_players(self):
        ZFUNC.userlist = {"alice": 1001, "bob": 1002}
        ZFUNC.steam_userlist = {"alice": "steam-1", "carol": "steam-3"}
        calls = []

        def fetch(**kwargs):
            calls.append(kwargs)
            return {
                "alice": [{"Duration_Second": 3600}],
                "bob": [{"Duration_Second": 7200}],
                "unconfigured": [{"Duration_Second": 360000}],
            }, 1

        ZFUNC.fetch_history = fetch
        ZAPI.steam_api_recent_games = lambda api_key, steam_id: [
            {"name": "Game A", "playtime_2weeks": 60}
        ]

        result = ZFUNC.recentgames_process("alice")

        self.assertIn("📊 总计时长：2.0h", result)
        self.assertIn("📈 占所有玩家总时长：40.0%", result)
        self.assertEqual(len(calls), 1)
        self.assertFalse(calls[0]["filter_official"])
        self.assertNotIn("userid", calls[0])

    def test_recent_share_uses_unrounded_hours(self):
        ZFUNC.userlist = {"alice": 1001, "bob": 1002}
        ZFUNC.steam_userlist = {}
        ZFUNC.fetch_history = lambda **kwargs: (
            {"alice": [{"Duration_Second": 61}], "bob": [{"Duration_Second": 122}]},
            1,
        )

        result = ZFUNC.recentgames_process("alice")

        self.assertIn("👑 王者荣耀: 0.0h", result)
        self.assertIn("📈 占所有玩家总时长：33.3%", result)

    def test_recent_share_handles_no_playtime(self):
        ZFUNC.fetch_history = lambda **kwargs: ({}, 0)
        ZAPI.steam_api_recent_games = lambda *args: []

        result = ZFUNC.recentgames_process("alice")

        self.assertIn("最近2周没有游戏记录", result)
        self.assertIn("📈 占所有玩家总时长：0.0%", result)

    def test_wallpaper_engine_is_excluded_before_recent_totals_and_ranking(self):
        ZFUNC.steam_userlist = {"alice": "11", "bob": "12", "idle": "13"}
        ZFUNC.fetch_history = lambda **kwargs: ({"alice": [{"Duration_Second": 3600}]}, 1)

        def recent(key, steam_id):
            games = [{"appid": 431960, "name": "Wallpaper Engine", "playtime_2weeks": 600}]
            if steam_id != "13":
                games.append({"appid": 10, "name": "Game", "playtime_2weeks": 60})
            return games

        ZAPI.steam_api_recent_games = recent
        summary = ZFUNC.recentgames_process("alice")
        self.assertIn("📊 总计时长：2.0h", summary)
        self.assertIn("📈 占所有玩家总时长：66.7%", summary)
        self.assertNotIn("Wallpaper Engine", summary)
        with patch.object(ZAPI, "steam_player_names", return_value={}) as names, \
             patch.object(GEN_GAMETIME, "gen") as generate:
            ZFUNC.gametime_rank_process()
        rows, games, _ = generate.call_args.args
        self.assertEqual([(row["player"], row["total"]) for row in rows],
                         [("Alice", 2), ("bob", 1)])
        self.assertEqual(games, ["王者荣耀", "Game"])
        self.assertEqual(generate.call_args.kwargs["steam_players"],
                         {"Game": [("未知昵称", 1), ("未知昵称", 1)]})
        names.assert_called_once_with("test-key", {"11", "12"})

    def test_rank_keeps_game_order_and_image_contract(self):
        generated = []
        ZFUNC.fetch_history = lambda **kwargs: (
            {"alice": [{"Duration_Second": 7200}]},
            1,
        )
        ZAPI.steam_api_recent_games = lambda api_key, steam_id: [
            {"name": "Game A", "playtime_2weeks": 60}
        ]
        GEN_GAMETIME.gen = lambda rows, games, path, title, icons, steam_players: generated.append(
            (rows, games, path, title)
        )

        text, picture_path = ZFUNC.gametime_rank_process(days=14)

        self.assertEqual(text, "")
        self.assertEqual(generated[0][1], ["王者荣耀", "Game A"])
        self.assertEqual(generated[0][2], picture_path)
        self.assertTrue(picture_path.endswith(".png"))
        self.assertEqual(generated[0][3], "最近14天游戏时长排行")

    def test_rank_uses_validated_recent_game_icons_without_an_extra_store_call(self):
        ZFUNC.fetch_history = lambda **kwargs: ({}, 0)
        ZFUNC.steam_userlist = {"alice": "steam-1", "bob": "steam-2"}
        games = [
            {"name": "One", "playtime_2weeks": 60, "appid": 10, "img_icon_url": "a" * 40},
            {"name": "Two", "playtime_2weeks": 30, "appid": 20, "img_icon_url": "bad"},
            {"name": "Three", "playtime_2weeks": 5, "appid": "../x", "img_icon_url": "b" * 40},
        ]
        art = Image.new("RGB", (32, 32), "blue")
        url = ZAPI.steam_app_icon_url(10, "a" * 40)
        with (patch.object(ZAPI, "steam_api_recent_games", return_value=games) as recent,
              patch.object(ZAPI, "steam_app_assets") as store,
              patch.object(GAME_ACTIVITY.zfile, "load_battle_report_images", return_value={url: art}) as load,
              patch.object(GEN_GAMETIME, "gen") as gen):
            ZFUNC.gametime_rank_process()
            self.assertEqual(recent.call_count, 2)
            self.assertEqual(list(load.call_args.args[0]), [url])
            self.assertIs(load.call_args.kwargs["download"], ZAPI.steam_image_bytes)
            self.assertEqual(gen.call_args.kwargs["icons"], {"One": art})
            self.assertEqual(gen.call_args.args[1], ["One", "Two", "Three"])
            ZFUNC.recentgames_process("alice")
            load.assert_called_once()
            store.assert_not_called()

    def test_steam_details_show_account_names_but_rank_remains_merged(self):
        ZFUNC.fetch_history = lambda **kwargs: ({"alice": [{"Duration_Second": 3600}]}, 1)
        ZFUNC.steam_userlist = {"alice": "11", "alt": "12", "idle": "13"}
        ZFUNC.sameuser = {"alice": ["alice", "alt"]}
        ZFUNC.namenick["alt"] = "小号"
        minutes = {"11": 120, "12": 60, "13": 0}
        ZAPI.steam_api_recent_games = lambda key, sid: [{"name": "Game", "playtime_2weeks": minutes[sid]}]
        with (patch.object(ZAPI, "steam_player_names", return_value={"11": "Steam A"}) as names,
              patch.object(GEN_GAMETIME, "gen") as gen):
            ZFUNC.gametime_rank_process()
            names.assert_called_once_with("test-key", {"11", "12"})
            rows, games, _ = gen.call_args.args
            self.assertEqual([(r["player"], r["total"]) for r in rows], [("Alice", 4)])
            players = gen.call_args.kwargs["steam_players"]
            self.assertEqual(players, {"Game": [("Steam A", 2), ("未知昵称", 1)]})
            with patch.object(GEN_GAMETIME.ui.Card, "text", autospec=True) as text:
                GEN_GAMETIME.render(rows, games, "游戏时长排行", steam_players=players)
            labels = [call.args[3] for call in text.call_args_list]
            detail = labels[labels.index("Steam 明细"):]
            self.assertIn("Steam A", detail)
            self.assertIn("未知昵称", detail)
            self.assertNotIn("Alice", detail)
            self.assertNotIn("小号", detail)
            ZFUNC.recentgames_process("alice")
            names.assert_called_once()

    def test_rank_preserves_steam_failure_context(self):
        ZFUNC.userlist = {}
        ZAPI.steam_api_recent_games = lambda api_key, steam_id: (_ for _ in ()).throw(
            RuntimeError("steam unavailable")
        )

        with self.assertRaisesRegex(
            Exception,
            "steam_recent_games_error: alice",
        ):
            ZFUNC.gametime_rank_process()


class GameTimeCardTests(unittest.TestCase):
    def test_rank_and_game_breakdown_use_merged_unrounded_values(self):
        rows = GEN_GAMETIME.merge_gametime_rows([
            {"realname": "甲", "games": {"王者荣耀": 1.0}, "total": 1.0},
            {"realname": "小号", "games": {"A": 1.0}, "total": 1.0},
            {"realname": "乙", "games": {"A": 1.5, "B": .25}, "total": 1.75},
            {"realname": "丙", "games": {"王者荣耀": .04}, "total": .04},
        ], {"甲": ["甲", "小号"]})
        original = deepcopy(rows)
        ui = GEN_GAMETIME.ui
        with (patch.object(ui.Card, "text", autospec=True) as text,
              patch.object(ui.Card, "gauge", autospec=True) as gauge,
              patch.object(ui.Card, "metric", autospec=True) as metric):
            image = GEN_GAMETIME.render(rows, ["王者荣耀", "A", "B"], "最近7天游戏时长排行", {})
        self.assertEqual(image.width, ui.WIDTH)
        self.assertLess(GEN_GAMETIME.PLAYER_HEIGHT, ui.ROW)
        self.assertEqual([call.args[2] for call in gauge.call_args_list],
                         [gauge.call_args_list[0].args[2] + i * GEN_GAMETIME.PLAYER_HEIGHT for i in range(3)])
        for call in gauge.call_args_list:
            self.assertLess(2 * call.kwargs["radius"] + call.kwargs["stroke"], GEN_GAMETIME.PLAYER_HEIGHT)
        self.assertEqual(rows, original)
        self.assertEqual([call.args[3] for call in gauge.call_args_list], [1, .875, .02])
        labels = [call.args[3] for call in text.call_args_list]
        for label in ("王者近 7 天 · Steam 近 14 天", "3 位玩家  ·  3 款游戏", "小号", "1.0h", "52.8%", "<0.1"):
            self.assertIn(label, labels)
        self.assertEqual(labels[labels.index("A"):labels.index("玩家")],
                         ["A", "2.5 h", "66.0%", "王者荣耀", "1.0 h", "27.4%", "B", "0.2 h", "6.6%"])
        labels = labels[labels.index("玩家"):]
        self.assertEqual([s for s in labels if s in ("甲", "乙", "丙", "A", "B")],
                         ["甲", "乙", "丙", "A", "乙", "甲", "B", "乙"])
        self.assertEqual([call.args[4] for call in metric.call_args_list],
                         [1, 1, None, 1.75, .04, None, 2.5, .25])

    def test_distribution_groups_only_after_eight_and_preserves_all_details(self):
        times = {f"App{i}": i + .02 for i in range(10)}
        rows = [{"player": "甲", "games": times, "total": sum(times.values())}]
        games = GEN_GAMETIME._games(rows, list(times))
        self.assertEqual(GEN_GAMETIME._distribution_games(games[:8]), games[:8])
        for count in (9, 10):
            shown = GEN_GAMETIME._distribution_games(games[:count])
            self.assertEqual(len(shown), 8)
            self.assertEqual(shown[:7], games[:7])
            self.assertEqual(shown[7].name, f"其他（{count - 7} 款）")
            self.assertAlmostEqual(sum(g.total for g in shown), sum(g.total for g in games[:count]))
        icons = {name: Image.new("RGB", (32, 32), "teal") for name in times}
        with (patch.object(GEN_GAMETIME.ui.Card, "text", autospec=True) as text,
              patch.object(GEN_GAMETIME.ui, "app_icon") as draw_icon):
            GEN_GAMETIME.render(rows, list(times), "游戏时长排行", icons)
        labels = [call.args[3] for call in text.call_args_list]
        self.assertIn("1 位玩家  ·  10 款游戏", labels)
        self.assertIn("其他（3 款）", labels)
        self.assertIn("3.1 h", labels)
        self.assertEqual([s for s in labels[labels.index("Steam 明细"):] if s in times],
                         list(reversed(times)))
        self.assertEqual(draw_icon.call_count, 7 + len(times))

    def test_single_platform_does_not_repeat_the_time_or_show_an_empty_column(self):
        for game, heading, period in (("王者荣耀", "王者荣耀时长", "近 7 天"), ("Game", "Steam 时长", "近 14 天")):
            with (self.subTest(game=game),
                  patch.object(GEN_GAMETIME.ui.Card, "text", autospec=True) as text):
                GEN_GAMETIME.render([{"player": "玩家甲", "games": {game: 5}, "total": 5}],
                                    [game], "最近7天游戏时长排行", {})
                labels = [call.args[3] for call in text.call_args_list]
                self.assertIn(heading, labels)
                self.assertIn(period, labels)
                self.assertIn("100.0%", labels)
                self.assertNotIn("总时长", labels)
                self.assertEqual("Steam 明细" in labels, game == "Game")

    def test_long_games_and_emoji_render_to_a_fixed_width_png_without_network(self):
        title = "游戏名字很长" * 5 + " Steam Game Deluxe Edition"
        rows = [{"player": "玩家🎲", "games": {title: 2}, "total": 2,
                 "subs": ["(很长很长的小号名字 1.1h)", "(小号二 0.2h)"]}]
        details = GEN_GAMETIME._games(rows, [title])
        self.assertEqual("".join(details[0].lines).replace(" ", ""), title.replace(" ", ""))
        self.assertGreater(len(details[0].lines), 2)
        with TemporaryDirectory() as directory:
            emoji = Path(directory) / "emoji.png"
            Image.new("RGBA", (72, 72), "orange").save(emoji)
            path = str(Path(directory) / "report" / "gametime.png")
            with patch.object(GEN_GAMETIME.emoji_renderer, "ensure_twemoji_png", return_value=emoji) as cache:
                self.assertEqual(GEN_GAMETIME.gen(rows, [title], path), path)
                self.assertTrue(cache.called)
            with Image.open(path) as image:
                self.assertEqual(image.format, "PNG")
                self.assertEqual(image.width, GEN_GAMETIME.ui.WIDTH)
                image.verify()


if __name__ == "__main__":
    unittest.main()

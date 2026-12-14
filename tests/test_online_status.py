from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from tools.debugger import import_project_module


ONLINE_STATUS = import_project_module("glorybond.features.game.online_status")
ZAPI = import_project_module("glorybond.integrations.api")
ZFUNC = import_project_module("glorybond.features.facade")


class OnlineStatusTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(ONLINE_STATUS, "data_root", root))

    def test_card_uses_fixed_columns_and_keeps_steam_titles_beside_their_icons(self):
        from glorybond.rendering import gen_online_status as view
        from glorybond.storage import files

        icons = files.load_online_status_icons()
        self.assertEqual(set(icons), {"honor_of_kings", "steam"})
        photo = Image.new("RGB", (40, 40), "teal")
        avatar = Image.new("RGB", (40, 40), "orange")
        matches = [
            {"mode": "排位赛", "duration": 12, "players": [
                {"name": "玩家甲", "job": "王者", "hero": "英雄甲", "icon": "a", "avatar": "user"},
                {"name": "玩家乙", "job": "星耀", "hero": "英雄乙", "icon": "missing"}]},
            {"mode": "巅峰赛", "duration": 6, "players": [
                {"name": "玩家丙", "job": "荣耀王者", "hero": "英雄丙", "icon": "c"}]},
        ]
        with (patch.object(view.ui.Card, "text", autospec=True) as text,
              patch.object(view.ui.Card, "circle_image", autospec=True) as faces,
              patch.object(view, "_app_icon", wraps=view._app_icon) as apps):
            view.render(matches, [{"name": "玩家丁", "avatar": "user"}],
                        [{"name": "Steam玩家", "game": "游戏名", "icon": "app", "avatar": "user"},
                         {"name": "Steam空闲"}],
                        {"a": photo, "c": photo, "app": photo, "user": avatar}, checked="12:00", platform_icons=icons)
        positions = {c.args[3]: c.args[1:3] for c in text.call_args_list}
        self.assertFalse({"英雄甲", "英雄乙", "英雄丙"} & positions.keys())
        activity_x = positions["排位赛"][0]
        name_x = positions["玩家甲"][0]
        avatar_x, hero_x = [c.args[2] for c in faces.call_args_list[:2]]
        self.assertLess(avatar_x, name_x)
        self.assertLess(name_x, activity_x)
        self.assertLess(activity_x + view.MATCH_WIDTH / 2, hero_x - 48)
        self.assertLess(activity_x, positions["游戏名"][0])
        for call in text.call_args_list:
            if call.args[3] in ("排位赛", "12 分钟", "巅峰赛", "6 分钟"):
                self.assertEqual(call.args[1], activity_x)
                self.assertEqual(call.args[7], "c")
        self.assertEqual({positions[k][0] for k in ("玩家乙", "玩家丙", "玩家丁", "星耀", "Steam玩家", "Steam空闲")},
                         {name_x})
        self.assertEqual([c.args[2] for c in faces.call_args_list if c.args[1] is avatar], [avatar_x] * 3)
        self.assertEqual([c.args[2] for c in faces.call_args_list if c.args[1] is photo], [hero_x] * 2)
        statuses = [c.args[1] for c in text.call_args_list if c.args[3] == "在线"]
        self.assertEqual(len(statuses), 2)
        self.assertEqual(statuses[0], statuses[1])
        first_hero_y = faces.call_args_list[1].args[3]
        second_hero_y = positions["—"][1]
        self.assertEqual(positions["排位赛"][1], (positions["玩家甲"][1] + positions["玩家乙"][1]) / 2)
        self.assertLess(positions["排位赛"][1], (first_hero_y + second_hero_y) / 2)
        self.assertLess((first_hero_y + second_hero_y) / 2, positions["12 分钟"][1])
        self.assertLess(positions["玩家乙"][1] - positions["玩家甲"][1], positions["玩家丙"][1] - positions["玩家乙"][1])
        self.assertEqual(positions["6 分钟"][1], positions["荣耀王者"][1])
        self.assertEqual([c.args[1] for c in apps.call_args_list], [icons["honor_of_kings"], icons["steam"], photo])
        _, _, icon_left, icon_y, size = apps.call_args.args
        self.assertEqual(icon_left + size / 2, hero_x)
        self.assertEqual(icon_y, positions["游戏名"][1])
        self.assertTrue(0 < icon_left - positions["游戏名"][0] < size / 2)

    def test_each_active_match_has_one_solid_line_without_dots_and_idle_has_none(self):
        from glorybond.rendering import gen_online_status as view

        matches = [
            {"mode": "排位赛", "duration": 12, "players": [{"name": name} for name in "甲乙丙"]},
            {"mode": "排位赛", "duration": 12, "players": [{"name": name} for name in "丁戊"]},
            {"mode": "巅峰赛", "duration": None, "players": [{"name": "己"}]},
        ]
        card = view.render(matches, [{"name": "庚"}], [], {}, checked="12:00", platform_icons={})
        self.assertEqual(card.width, 800)
        scale = card.width / view.ui.WIDTH
        top = view.TOP + view.TITLE
        x = round(view.GROUP_X * scale)
        white = (255, 255, 255)
        self.assertLess(view.MATCH_X + view.MATCH_WIDTH / 2, view.GROUP_X)
        self.assertLess(view.GROUP_X, view.ICON_X - 48)
        for start, count in ((0, 3), (3, 2), (5, 1)):
            center = top + start * view.ROW + count * view.ROW // 2
            half_span = (count - 1) * view.MATCH_ROW // 2
            line = card.getpixel((x, round(center * scale)))
            self.assertGreater(line[1] - line[0], 60)
            # Keep the solid-colour check clear of the resampled rounded ends.
            for y in range(round((center - half_span - 24) * scale), round((center + half_span + 24) * scale)):
                self.assertEqual(card.getpixel((x, y)), line)
            for direction in (-1, 1):
                self.assertEqual(card.getpixel((x, round((center + direction * (half_span + 36)) * scale))), white)
        for offset in (3, 5, 6, 6.5):
            self.assertEqual(card.getpixel((x, round((top + offset * view.ROW) * scale))), white)
        for side in (x - 4, x + 4):
            strip = card.crop((side, round((top + 8) * scale), side + 1, round((top + 7 * view.ROW) * scale)))
            self.assertTrue(all(low >= 250 for low, _ in strip.getextrema()))

    def test_online_only_downsamples_proportionally_including_empty_and_partial_cards(self):
        from glorybond.rendering import gen_online_status as view

        self.assertEqual(view.ui.WIDTH, 1200)
        for partial in (False, True):
            card = view.render([], [], [], {}, checked="12:00", platform_icons={}, partial=partial)
            self.assertEqual(card.size, (800, round((374 + 54 * partial) * 800 / 1200)))

    def test_qq_card_groups_a_shared_game_and_uses_cached_icons_without_requerying_players(self):
        from glorybond.config import settings
        from glorybond.rendering import gen_online_status
        from glorybond.storage import files

        def camp(*, reqtype, userid, roleid):
            if reqtype == "profile":
                return {"roleList": [{"roleName": f"玩家{userid}", "shortRoleJobName": "星耀", "gameOnline": 1 if userid == 3 else 2}]}
            return {"isGaming": userid != 3, "gaming": {"battleId": "group", "heroId": 107,
                                                        "duration": 8, "mapName": "排位赛"}}

        def steam(key, steam_id):
            return {"personaname": "朋友", "personastate": 1, "gameid": "11" if steam_id != "idle" else "",
                    "gameextrainfo": "A Game With A Very Long Name That Wraps" if steam_id == "a" else ""}

        blob = BytesIO()
        Image.new("RGB", (50, 50), "teal").save(blob, format="PNG")
        with (TemporaryDirectory() as tmp,
              patch.object(files, "temp_path", tmp), patch.object(settings, "battle_image_cache_path", tmp),
              patch.multiple(ONLINE_STATUS, userlist={"p": 1, "q": 2, "r": 3}, roleidlist={"p": 4, "q": 5, "r": 6},
                             player_client_config={"enabled": False, "hero_avatar_url_template": "https://test/{hero_id}"},
                             steam_userlist={"a": "a", "b": "b", "c": "idle"}),
              patch.dict(ONLINE_STATUS.confs, {"Steam": {"api_key": "test"}}),
              patch.object(ZFUNC, "wzry_get_official", side_effect=camp) as source,
              patch.object(ZAPI, "steam_api_user_status", side_effect=steam) as presence,
              patch.object(ZAPI, "steam_app_assets", return_value={"11": {"icon": "test-icon", "name": "游戏"}}) as apps,
              patch.object(ZAPI, "steam_image_bytes", return_value=blob.getvalue()) as icon,
              patch.object(ZAPI, "wzry_battle_image_bytes", return_value=blob.getvalue()) as hero,
              patch.object(gen_online_status, "render", wraps=gen_online_status.render) as draw):
            text, errors = ZFUNC.online_process()
            apps.assert_not_called()
            draw.assert_not_called()
            source.reset_mock()
            presence.reset_mock()
            result = ZFUNC.online_process(with_image=True)
            self.assertEqual((result["text"], result["error_report"]), (text, errors))
            self.assertEqual((source.call_count, presence.call_count), (5, 3))
            apps.assert_called_once_with({"11"})
            matches, idle, steam_rows, images = draw.call_args.args
            self.assertEqual([len(m["players"]) for m in matches], [2])
            self.assertEqual([p["name"] for p in idle], ["玩家3"])
            self.assertEqual(steam_rows[1]["game"], "游戏")
            self.assertFalse(steam_rows[2]["game"])
            self.assertEqual(set(images), {"https://test/107", "test-icon"})
            with Image.open(result["image_path"]) as card:
                self.assertEqual((card.format, card.width), ("PNG", 800))
            second = ZFUNC.online_process(with_image=True)
            self.assertNotEqual(result["image_path"], second["image_path"])
            self.assertTrue(Path(result["image_path"]).is_file())
            icon.assert_called_once()
            hero.assert_called_once()

    def test_portraits_follow_the_registered_role_and_idle_steam_player(self):
        from glorybond.config import settings
        from glorybond.rendering import gen_online_status
        from glorybond.storage import files

        role_icon = "https://thirdqq.qlogo.cn/role/registered"
        steam_icon = "https://avatars.steamstatic.com/" + "b" * 40 + "_full.jpg"
        other = {"roleId": 73, "gameOnline": 1, "roleName": "其他区", "roleIcon": "https://qlogo.cn/other"}

        def camp(*, reqtype, userid, roleid):
            if reqtype == "profile":
                return {"roleList": [other, {"roleId": str(roleid), "gameOnline": 2 if userid != 3 else 0,
                                            "roleName": f"昵称{userid}", "roleIcon": role_icon}]}
            if userid == 2:
                raise TimeoutError("unavailable")
            return {"isGaming": True, "gaming": {"heroId": 107, "battleId": "one", "duration": 5}}

        blob = BytesIO()
        Image.new("RGB", (50, 50), "orange").save(blob, format="PNG")
        with (TemporaryDirectory() as tmp,
              patch.object(files, "temp_path", tmp), patch.object(settings, "battle_image_cache_path", tmp),
              patch.multiple(ONLINE_STATUS, userlist={"p": 1, "q": 2, "r": 3}, roleidlist={"p": 4, "q": 5, "r": 6},
                             player_client_config={"enabled": False}, steam_userlist={"a": "a"}),
              patch.dict(ONLINE_STATUS.confs, {"Steam": {"api_key": "test"}}),
              patch.object(ZFUNC, "wzry_get_official", side_effect=camp) as source,
              patch.object(ZAPI, "steam_api_user_status", return_value={
                  "personaname": "朋友", "personastate": 1, "avatarfull": steam_icon}) as presence,
              patch.object(ZAPI, "steam_app_assets") as apps,
              patch.object(ZAPI, "steam_image_bytes", return_value=blob.getvalue()) as steam_download,
              patch.object(ZAPI, "wzry_battle_image_bytes", return_value=blob.getvalue()) as role_download,
              patch.object(gen_online_status, "render", wraps=gen_online_status.render) as draw):
            text, errors = ZFUNC.online_process()
            steam_download.assert_not_called()
            role_download.assert_not_called()
            source.reset_mock()
            presence.reset_mock()
            result = ZFUNC.online_process(with_image=True)
            self.assertEqual((source.call_count, presence.call_count), (5, 1))
            self.assertIn("在线 2 人", text)
            self.assertIn("online.btlist", errors)
            self.assertNotIn("其他区", text)
            self.assertNotIn("https://", text + errors)
            self.assertTrue(Path(result["image_path"]).exists())
            matches, idle, steam, images = draw.call_args.args
            self.assertEqual(matches[0]["players"][0]["avatar"], role_icon)
            self.assertEqual(idle[0]["avatar"], role_icon)
            self.assertEqual(steam[0]["avatar"], steam_icon)
            self.assertEqual(set(images), {role_icon, steam_icon})
            apps.assert_not_called()
            steam_download.assert_called_once_with(steam_icon, timeout=8)
            role_download.assert_called_once_with(role_icon, timeout=8)

    def test_steam_only_missing_artwork_and_failed_render_preserve_the_status(self):
        from glorybond.rendering import gen_online_status
        from glorybond.storage import files
        with (TemporaryDirectory() as tmp, patch.object(files, "temp_path", tmp),
              patch.multiple(ONLINE_STATUS, userlist={}, steam_userlist={"a": "steam"}, player_client_config={}),
              patch.dict(ONLINE_STATUS.confs, {"Steam": {"api_key": "test"}}),
              patch.object(ZAPI, "steam_api_user_status", return_value={
                  "personaname": "玩家", "personastate": 1, "gameid": "11", "gameextrainfo": "星露谷物语"}) as request,
              patch.object(ZAPI, "steam_app_assets", side_effect=TimeoutError),
              self.assertLogs(level="WARNING")):
            result = ZFUNC.online_process(with_image=True)
            self.assertTrue(Path(result["image_path"]).is_file())
            with patch.object(gen_online_status, "render", side_effect=OSError):
                fallback = ZFUNC.online_process(with_image=True)
            self.assertIsNone(fallback["image_path"])
            self.assertIn("星露谷物语", fallback["text"])
            self.assertEqual(request.call_count, 2)
            request.return_value = {}
            self.assertTrue(Path(ZFUNC.online_process(with_image=True)["image_path"]).is_file())
            request.side_effect = TimeoutError
            failed = ZFUNC.online_process(with_image=True)
            self.assertIsNone(failed["image_path"])
            self.assertIn("查询暂时失败", failed["text"])

    def test_partial_failures_keep_available_game_and_steam_results(self):
        originals = {
            "userlist": ONLINE_STATUS.userlist,
            "roleidlist": ONLINE_STATUS.roleidlist,
            "steam_userlist": ONLINE_STATUS.steam_userlist,
            "steam": ONLINE_STATUS.confs.get("Steam"),
            "official": ZFUNC.wzry_get_official,
            "hero": ZFUNC.safe_hero_name,
            "steam_api": ZAPI.steam_api_user_status,
        }
        ONLINE_STATUS.userlist = {"alice": 11, "bob": 22}
        ONLINE_STATUS.roleidlist = {"alice": 111, "bob": 222}
        ONLINE_STATUS.steam_userlist = {"steam-user": "steam-1"}
        ONLINE_STATUS.confs["Steam"] = {"api_key": "test-key"}

        def official_api(*, reqtype, userid, roleid):
            if userid == 22:
                raise RuntimeError("profile unavailable")
            if reqtype == "profile":
                return {
                    "roleList": [
                        {
                            "gameOnline": 2,
                            "roleName": "游戏昵称",
                            "shortRoleJobName": "王者",
                        }
                    ]
                }
            return {
                "isGaming": True,
                "gaming": {
                    "battleId": "battle-1",
                    "mapName": "排位赛",
                    "heroId": 123,
                    "duration": 8,
                },
            }

        ZFUNC.wzry_get_official = official_api
        ZFUNC.safe_hero_name = lambda hero_id: "赵云"
        ZAPI.steam_api_user_status = lambda api_key, steam_id: {
            "personaname": "Steam昵称",
            "personastate": 1,
            "gameextrainfo": "测试游戏",
        }
        try:
            message, error_report = ZFUNC.camp_online_process()
        finally:
            ONLINE_STATUS.userlist = originals["userlist"]
            ONLINE_STATUS.roleidlist = originals["roleidlist"]
            ONLINE_STATUS.steam_userlist = originals["steam_userlist"]
            ZFUNC.wzry_get_official = originals["official"]
            ZFUNC.safe_hero_name = originals["hero"]
            ZAPI.steam_api_user_status = originals["steam_api"]
            if originals["steam"] is None:
                ONLINE_STATUS.confs.pop("Steam", None)
            else:
                ONLINE_STATUS.confs["Steam"] = originals["steam"]

        self.assertIn("在线 1 人", message)
        self.assertIn("游戏昵称 王者  赵云", message)
        self.assertIn("Steam 在线 1 人", message)
        self.assertIn("Steam昵称  测试游戏", message)
        self.assertIn("在线遍历异常汇总 count=1", error_report)
        self.assertIn("online.profile", error_report)
        self.assertIn("bob", error_report)

    def test_no_online_users_keeps_empty_message_and_shows_friend_scope(self):
        originals = {
            "userlist": ONLINE_STATUS.userlist,
            "roleidlist": ONLINE_STATUS.roleidlist,
            "steam_userlist": ONLINE_STATUS.steam_userlist,
        }
        ONLINE_STATUS.userlist = {}
        ONLINE_STATUS.roleidlist = {}
        ONLINE_STATUS.steam_userlist = {}
        try:
            with patch.object(ONLINE_STATUS, 'player_client_config', {'enabled': True}):
                message, error_report = ZFUNC.online_process()
        finally:
            ONLINE_STATUS.userlist = originals["userlist"]
            ONLINE_STATUS.roleidlist = originals["roleidlist"]
            ONLINE_STATUS.steam_userlist = originals["steam_userlist"]

        self.assertEqual(message, "🐟🐟无人在线\n\n只跟踪王者好友")
        self.assertEqual(error_report, "")


class OnlineSecondaryTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.multiple(ONLINE_STATUS, data_root=root, userlist={"a": 1}, roleidlist={"a": 11},
                                         steam_userlist={}, player_client_config={"enabled": False}))
        self.path = ONLINE_STATUS.camp.session_path(root, online=True)
        self.path.parent.mkdir()
        self.path.touch()
        self.secondary = self.enterContext(patch.object(ONLINE_STATUS.camp.online_pool, "query"))
        self.primary = self.enterContext(patch.object(ZFUNC, "wzry_get_official"))
        self.enterContext(patch.object(ZFUNC, "safe_hero_name", return_value="测试英雄"))
        self.render = self.enterContext(patch.object(ONLINE_STATUS, "_online_image", return_value="card.png"))

    def test_each_entry_once_and_only_registered_playing_roles_get_another_call(self):
        users = {str(n): n for n in range(1, 27)}
        roles = {name: uid + 100 for name, uid in users.items()}

        def secondary(root, stopped, *, reqtype, userid, roleid):
            if reqtype == "profile":
                return {"roleList": [
                    {"roleId": -1, "roleName": "其他区", "gameOnline": 2},
                    {"roleId": str(roleid), "roleName": f"玩家{userid}",
                     "gameOnline": 2 if userid <= 3 else int(userid <= 9)},
                    {"roleId": -2, "roleName": "其他号", "gameOnline": 2}]}
            return {"isGaming": True, "gaming": {"battleId": "one", "mapName": "排位", "duration": 5}}

        self.secondary.side_effect = secondary
        with patch.multiple(ONLINE_STATUS, userlist=users, roleidlist=roles):
            result = ZFUNC.online_process(with_image=True)
        requests = [call.kwargs for call in self.secondary.call_args_list]
        self.assertEqual(len(requests), 29)
        self.assertCountEqual([(r["userid"], r["roleid"]) for r in requests if r["reqtype"] == "profile"],
                              [(n, n+100) for n in range(1, 27)])
        self.assertCountEqual([r["roleid"] for r in requests if r["reqtype"] == "btlist"], [101, 102, 103])
        self.assertEqual(result["error_report"], "")
        self.assertIn("在线 9 人", result["text"])
        self.assertNotIn("其他", result["text"])
        self.primary.assert_not_called()

    def test_failed_battle_only_retries_battle_on_primary_and_reports_recovery(self):
        self.secondary.side_effect = [
            {"roleList": [{"roleId": 11, "roleName": "昵称", "gameOnline": 2}]},
            ONLINE_STATUS.camp.CampError(-30107, "private-content"),
        ]
        self.primary.return_value = {"isGaming": True, "gaming": {"heroId": 123, "mapName": "排位", "duration": 9}}
        result = ZFUNC.online_process(with_image=True)
        self.primary.assert_called_once_with(reqtype="btlist", userid=1, roleid=11)
        self.assertIn("排位", result["text"])
        self.assertIn("-30107", result["error_report"])
        self.assertNotIn("private-content", result["error_report"])
        self.assertFalse(result["partial"])
        self.assertFalse(self.render.call_args.kwargs["partial"])

    def test_batch_stops_secondary_on_failure_and_keeps_successful_profiles(self):
        good = {"roleList": [{"roleId": 11, "roleName": "已查到", "gameOnline": 1}]}
        self.secondary.side_effect = [good, TimeoutError("private-content")]
        self.primary.return_value = {"roleList": [{"roleId": 12, "roleName": "补查", "gameOnline": 1}]}
        batch = ONLINE_STATUS._OnlineBatch()
        for uid in (1, 2, 3):
            batch.query(ONLINE_STATUS._online_role, reqtype="profile", userid=uid, roleid=uid + 10)
        self.assertEqual(self.secondary.call_count, 2)
        self.assertEqual([c.kwargs["userid"] for c in self.primary.call_args_list], [2, 3])
        self.assertIn("请求超时", batch.warning)
        self.assertNotIn("private-content", batch.warning)

    def test_missing_secondary_uses_legacy_primary_without_error(self):
        self.path.unlink()
        self.primary.return_value = {"roleList": [{"roleId": 11, "gameOnline": 0}]}
        self.assertEqual(ZFUNC.online_process(), ("🐟🐟无人在线", ""))
        self.primary.assert_called_once_with(reqtype="profile", userid=1, roleid=11)
        self.secondary.assert_not_called()

    def test_inflight_success_after_failure_is_kept_and_later_detail_uses_primary(self):
        first_started, fallback_started = Event(), Event()

        def secondary(root, stopped, *, userid, **kwargs):
            if userid == 1:
                first_started.set()
                if not fallback_started.wait(2):
                    raise AssertionError("fallback did not start")
                return {"roleList": [{"roleId": 11, "roleName": "昵称", "gameOnline": 2}]}
            if not first_started.wait(2):
                raise AssertionError("first request did not start")
            raise TimeoutError()

        def primary(*, userid, **kwargs):
            fallback_started.set()
            if userid == 2:
                return {"roleList": [{"roleId": 22, "gameOnline": 0}]}
            return {"isGaming": True, "gaming": {"mapName": "排位", "duration": 9}}

        self.secondary.side_effect = secondary
        self.primary.side_effect = primary
        with patch.multiple(ONLINE_STATUS, userlist={"a": 1, "b": 2}, roleidlist={"a": 11, "b": 22}):
            result = ZFUNC.online_process(with_image=True)
        self.assertEqual(self.secondary.call_count, 2)
        self.assertEqual([(c.kwargs["userid"], c.kwargs["reqtype"]) for c in self.primary.call_args_list],
                         [(2, "profile"), (1, "btlist")])
        self.assertFalse(result["partial"])
        self.assertIn("排位", result["text"])
        self.assertIn("count=1", result["error_report"])

    def test_invalid_secondary_and_failed_primary_return_one_report_not_empty_success(self):
        self.secondary.return_value = {"roleList": None}
        self.primary.side_effect = TimeoutError()
        result = ZFUNC.online_process(with_image=True)
        self.assertIn("暂时失败", result["text"])
        self.assertTrue(result["partial"])
        self.assertIn("营地在线查询副号", result["error_report"])
        self.assertIn("online.profile", result["error_report"])
        self.render.assert_not_called()
        self.assertEqual(self.primary.call_count, 1)

    def test_single_ai_status_never_loads_battle_and_reuses_secondary_path(self):
        self.secondary.return_value = {"roleList": [{"roleId": "11", "gameOnline": 2}]}
        self.assertEqual(ZFUNC.player_status_process("a")["data"]["game_state"], "playing")
        self.assertEqual(self.secondary.call_count, 1)
        self.primary.assert_not_called()
        error = RuntimeError("private-content")
        error.response = Mock(status_code=429)
        self.secondary.side_effect = error
        self.primary.return_value = {"roleList": [{"roleId": 11, "gameOnline": 1}]}
        result = ZFUNC.player_status_process("a")
        self.assertEqual(result["data"]["game_state"], "online")
        self.assertIn("HTTP 429", result["text"])
        self.assertNotIn("private-content", result["text"])
        self.primary.assert_called_once_with(reqtype="profile", userid=1, roleid=11)


if __name__ == "__main__":
    unittest.main()

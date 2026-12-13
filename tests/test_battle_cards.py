"""Exercise the QQ match images with synthetic data and no network requests."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from tools.debugger import import_project_module

UI = import_project_module("glorybond.rendering.battle_cards")
POWER = import_project_module("glorybond.rendering.gen_battle_power")
BATTLE = import_project_module("glorybond.rendering.gen_battle_res")
BUSINESS = import_project_module("glorybond.features.game.battle_power")
FACADE = import_project_module("glorybond.features.facade")


class BattleCardTests(unittest.TestCase):
    def test_grade_order_is_numeric_stable_per_side_without_changing_the_query_or_source(self):
        def player(name, grade):
            return {"basicInfo": {"roleId": name, "roleName": name}, "battleStats": {"gradeGame": grade}}

        ours = [player("甲", "9.8"), player("乙", None), player("丙", "11.1"),
                player("丁", 0), player("戊", 11.1)]
        theirs = [player("己", "NaN"), player("庚", 4), player("辛", 16)]
        data = {"head": {"roleId": "甲"}, "blueRoles": ours, "redRoles": theirs}
        renderer = BATTLE.BattleUIGenerator()
        with patch.object(renderer, "_draw_player_card") as draw:
            renderer.render(data)
        self.assertIs(renderer.me, ours[0])
        self.assertEqual([call.args[0]["basicInfo"]["roleName"] for call in draw.call_args_list],
                         list("丙戊甲丁乙辛庚己"))
        self.assertEqual([p["basicInfo"]["roleName"] for p in ours + theirs], list("甲乙丙丁戊己庚辛"))

    def test_power_and_prediction_use_a_separate_gauge_and_four_metrics(self):
        data = {"GameSeq": "123", "players": [
            {"side": "my", "isAuth": True, "singleLevel": 10, "nickname": "甲"},
            {"side": "op", "isAuth": True, "singleLevel": 20, "nickname": "乙"},
            {"side": "op", "isAuth": False, "singleLevel": 50, "nickname": "丙"},
        ]}
        for prediction in (False, True):
            with (
                self.subTest(prediction=prediction),
                patch.object(UI.Card, "gauge", autospec=True) as gauge,
                patch.object(UI.Card, "metric", autospec=True) as metric,
                patch.object(UI.Card, "text", autospec=True) as text,
            ):
                POWER.render(data, {}, prediction=prediction)
                self.assertEqual([call.args[3] for call in gauge.call_args_list], [.5, 1.])
                self.assertEqual(metric.call_count, 8)
                labels = [call.args[3] for call in text.call_args_list]
                self.assertIn("对局预言" if prediction else "对局底蕴", labels)
                self.assertEqual("GameSeq 123" in labels, not prediction)
                self.assertIn("营地未授权", labels)
                self.assertFalse(any(str(label).startswith("计入") for label in labels))
                self.assertNotIn("最高战力英雄", labels)
                self.assertEqual([call.args[1] for call in text.call_args_list if call.args[3] == "底蕴"],
                                 [call.args[1] for call in gauge.call_args_list])

    def test_best_hero_has_its_own_portrait_and_honor_after_the_four_metrics(self):
        data = {"players": [
            {"side": "my", "isAuth": True, "singleLevel": 10, "nickname": "甲",
             "maxHeroName": "李白", "maxHeroPower": 12680, "maxHeroTag": "广东省第23名",
             "maxHeroAvatarUrl": "best"},
            {"side": "op", "isAuth": False, "maxHeroName": "不可见", "maxHeroPower": 9136},
        ]}
        icon = Image.new("RGB", (64, 64), "grey")
        for prediction in (False, True):
            with (self.subTest(prediction=prediction),
                  patch.object(UI.Card, "text", autospec=True) as text,
                  patch.object(UI.Card, "metric", autospec=True) as metric,
                  patch.object(UI.Card, "circle_image", autospec=True) as portrait,
                  patch.object(UI.Card, "gauge", autospec=True) as gauge):
                POWER.render(data, {"best": icon}, prediction=prediction)
                labels = {call.args[3]: call.args[1:3] for call in text.call_args_list}
                self.assertEqual(labels["底蕴"][0], gauge.call_args.args[1])
                self.assertLess(gauge.call_args.args[1], 495)
                self.assertEqual(metric.call_count, 4)
                portrait.assert_called_once()
                _, image, x, y, diameter = portrait.call_args.args
                self.assertIs(image, icon)
                self.assertGreater(x, max(call.args[1] for call in metric.call_args_list))
                self.assertGreater(labels["12,680"][0], x + diameter / 2)
                self.assertGreater(labels["广东省第23名"][1], y + diameter / 2)
                self.assertEqual(labels["广东省第23名"][0], labels["最高战力英雄"][0])
                self.assertNotIn("李白", labels)
                self.assertNotIn("不可见", labels)
                self.assertNotIn("9,136", labels)

    def test_best_hero_without_artwork_or_title_keeps_its_name_and_power(self):
        card = UI.Card(600)
        with patch.object(card, "text") as text:
            POWER._best_hero(card, {"maxHeroName": "东皇太一", "maxHeroPower": 9123}, 350, {})
        self.assertEqual([c.args[2] for c in text.call_args_list], ["东皇太一", "9,123"])

    def test_hero_honor_is_centered_under_the_avatar_and_separate_from_rank(self):
        player = {"nickname": "甲", "isAuth": True, "heroTag": "杭州市\n No.23 \n",
                  "rankName": "荣耀王者", "rankStar": 56, "peakScore": 1862}
        card = UI.Card(700)
        with patch.object(card, "avatar") as avatar, patch.object(card, "text") as text:
            POWER._identity(card, player, 350, None)
        labels = {call.args[2]: call.args for call in text.call_args_list}
        honor = labels["杭州市第23名"]
        hero_x, hero_y = avatar.call_args.args[2:4]
        self.assertEqual(honor[0], hero_x)
        self.assertGreater(honor[1], hero_y + avatar.call_args.kwargs["size"] / 2)
        self.assertEqual(honor[6], "c")
        self.assertLess(labels["甲"][5], 600)
        self.assertEqual(labels["甲"][0], labels["巅峰 1862"][0])
        self.assertLess(honor[0], labels["甲"][0])

    def test_long_region_preserves_rank_and_small_avatar_fits_three_characters(self):
        card = UI.Card(600)
        label, size = POWER._honor_label(card, "广东省广州市天河区\nNo.129")
        self.assertTrue(label.endswith("天河区第129名"))
        self.assertLessEqual(card.font(size, 450).getlength(label), 150 * UI.SCALE)
        with patch.object(card, "text", wraps=card.text) as text:
            card.avatar(None, "示例名", 124, 300, size=76)
        args = text.call_args.args
        self.assertLessEqual(card.font(args[3], args[5]).getlength(args[2]), args[7] * UI.SCALE)

    def test_common_scale_uses_the_max_of_both_teams_without_rescaling_the_minimum_to_zero(self):
        scale = UI.Column.from_values([10, 40, None])
        self.assertEqual([scale.fraction(v) for v in (10, 40, None)], [.25, 1, 0])
        self.assertNotEqual(scale.colors(10, UI.TEAL), scale.colors(40, UI.TEAL))
        self.assertIsNone(scale.colors(None, UI.TEAL)[1])
        self.assertEqual(UI.Column.from_values([0, 0]).fraction(0), 0)
        self.assertEqual(UI.Column.from_values([10, 10]).intensity(10), .5)

    def test_registration_uses_ids_only_and_avatars_show_names_only_as_a_fallback(self):
        with patch.multiple(UI.settings, userlist={"a": 4}, extra_useridlist={"c": 18},
                            roleidlist={"d": 77}, extra_roleidlist={"b": "88"}):
            card = UI.Card(600)
        for identity in ({"userId": "4"}, {"userId": 18}, {"roleId": "77"}, {"roleId": 88}):
            self.assertTrue(card.is_member(identity))
        self.assertFalse(card.is_member({"roleName": "a"}))
        icon = Image.new("RGB", (64, 64), "grey")
        with patch.object(card, "text", wraps=card.text) as text:
            card.avatar(icon, "英雄", 100, 300)
            text.assert_not_called()
            card.avatar(None, "英雄", 700, 300)
            self.assertEqual(text.call_args.args[2], "英雄")

    def test_member_marker_is_a_narrow_bar_preserving_the_row_color(self):
        card = UI.Card(900, corners=POWER._team_colors([30, 20])[0])
        rows = [UI.Row(UI.ROW, (255, 235, 236), member, False) for member in (False, True, False)]
        card.team(300, 1, [(535, "KDA")], rows)
        image = card.finish(None)
        y = 300 + UI.CAP + UI.ROW * 3 // 2
        bar = [x for x in range(30, 65) if image.getpixel((x, y))[0] < 135]
        self.assertIn(43, bar)
        self.assertIn(len(bar), range(3, 6))
        for x in (43, 65, 200):
            self.assertGreater(image.getpixel((x, y - UI.ROW))[0], 240)
        for x in (65, 120, 200, 500):
            self.assertEqual(image.getpixel((x, y)), image.getpixel((x, y - UI.ROW)))

    def test_gradients_keep_both_corners_and_blend_at_the_row_boundary(self):
        card = UI.Card(900, corners=POWER._team_colors([30, 20])[0])
        rows = [UI.Row(UI.ROW, (amount, 245, 222), False, False) for amount in (210, 235)]
        card.team(300, 0, [(535, "KDA")], rows)
        image = card.finish(None)
        left, right = image.getpixel((10, 10)), image.getpixel((1190, 10))
        self.assertGreater(left[1], left[0])
        self.assertGreater(right[0], right[2])
        boundary = 300 + UI.CAP + UI.ROW
        samples = [image.getpixel((68, boundary + dy)) for dy in (-60, -1, 1, 60)]
        self.assertLess(samples[0][0], samples[-1][0])
        self.assertLessEqual(max(abs(a - b) for a, b in zip(samples[1], samples[2])), 2)

    def test_missing_private_values_and_incomplete_history_do_not_become_fake_bars(self):
        self.assertEqual(POWER._metrics({"isAuth": False, "powerNum": 999999}), {})
        row = POWER._metrics({"isAuth": True, "totalCnt": 0, "mvpCnt": 0, "winNum": 3, "loseNum": 0})
        self.assertEqual(row["games"], 3)
        self.assertIsNone(row["mvp"])
        self.assertIsNone(row["hero"])
        self.assertEqual(POWER._metrics({"isAuth": True, "totalCnt": 5, "mvpCnt": 0})["mvp"], 0)
        self.assertIsNone(POWER._team_level({"level": 0}))

    def test_power_direction_uses_evaluated_totals_and_preserves_matchup_perspective(self):
        data = {"GameSeq": "123", "roleid": 21, "mySide": {"level": 56}, "opSide": {"level": 37},
                "players": [{"side": "my", "roleId": 11, "nickname": "甲", "isAuth": False},
                            {"side": "op", "roleId": "21", "nickname": "乙", "isAuth": True, "singleLevel": 8}],
                "matchup": {"winRate": .53, "sampleMatches": 42}}
        with patch.object(UI.Card, "team", autospec=True) as team, patch.object(UI.Card, "text", autospec=True) as text:
            POWER.render(data, {})
        self.assertEqual([c.kwargs["palette"] for c in team.call_args_list], [UI.CORAL, UI.TEAL])
        labels = [c.args[3] for c in text.call_args_list]
        self.assertLess(labels.index("乙"), labels.index("甲"))
        self.assertLess(labels.index("37.0"), labels.index("56.0"))
        self.assertIn("对方英雄对位胜率", labels)
        self.assertIn("53.0%", labels)
        self.assertNotIn("我", labels)
        self.assertTrue(team.call_args_list[0].args[4][0].current)
        self.assertIn("GameSeq 123", labels)
        self.assertFalse({"底蕴较高", "底蕴较低", "我方高", "对方高"} & set(labels))

    def test_team_colors_follow_relative_gap_without_swapping_positions(self):
        near, _ = POWER._team_colors([51, 49])
        far, palettes = POWER._team_colors([60, 40])
        self.assertEqual(palettes, (UI.TEAL, UI.CORAL))
        self.assertLess(far[0][0], near[0][0])
        self.assertLess(far[1][1], near[1][1])
        self.assertEqual(POWER._team_colors([40, 60]), (far[::-1], palettes[::-1]))
        for other in (None, 25):
            corners, palettes = POWER._team_colors([25, other])
            self.assertEqual(palettes, (UI.NEUTRAL, UI.NEUTRAL))
            self.assertEqual(corners[0], corners[1])

    def test_power_ranking_is_stable_within_each_side_and_uses_one_player_scale(self):
        players = [
            {"nickname": name, "side": side, "singleLevel": value, "isAuth": value != 99}
            for name, side, value in (("甲", "my", 99), ("乙", "op", 5), ("丙", "my", 5),
                                      ("丁", "my", 10), ("戊", "op", 10), ("己", "my", 10))
        ]
        data = {"players": players, "mySide": {"level": 25}, "opSide": {"level": 15}}
        with patch.object(UI.Card, "team", autospec=True) as team, patch.object(UI.Card, "text", autospec=True) as text:
            POWER.render(data, {})
        labels = [c.args[3] for c in text.call_args_list if c.args[3] in list("甲乙丙丁戊己")]
        self.assertEqual(labels, list("丁己丙甲戊乙"))
        self.assertEqual([p["nickname"] for p in data["players"]], list("甲乙丙丁戊己"))
        ours, theirs = [c.args[4] for c in team.call_args_list]
        self.assertEqual(ours[0].tint, theirs[0].tint)
        self.assertEqual(ours[2].tint, theirs[1].tint)
        self.assertGreater(ours[0].tint[1], ours[0].tint[0])
        self.assertLess(ours[2].tint[1], ours[2].tint[0])
        self.assertEqual(ours[-1].tint, POWER._player_tint(None, 8, 1))

    def test_defeat_uses_query_side_and_explicit_sequence(self):
        data = {"head": {"roleId": "7", "gameResult": False}, "gameSeq": "old",
                "redRoles": [{"basicInfo": {"roleId": 9, "roleName": "甲", "isMe": True}}],
                "blueRoles": [{"basicInfo": {"roleId": 7, "roleName": "乙"}}]}
        with patch.object(UI.Card, "team", autospec=True) as team, patch.object(UI.Card, "text", autospec=True) as text:
            BATTLE.BattleUIGenerator().render(data, gameseq="42")
        loss, win = [c.args[4][0].tint for c in team.call_args_list]
        self.assertGreater(loss[0], loss[1])
        self.assertGreater(win[1], win[0])
        labels = [c.args[3] for c in text.call_args_list]
        self.assertLess(labels.index("乙"), labels.index("甲"))
        self.assertIn("失败", labels)
        self.assertIn("GameSeq 42", labels)
        self.assertNotIn("GameSeq old", labels)

    def test_cached_image_uses_request_without_rewriting_the_snapshot(self):
        history = BUSINESS.BattlePowerHistory
        payload = {"roleid": 99, "players": [], "mySide": {}, "opSide": {}}
        with patch.object(history, "load", return_value=payload), patch.object(history, "image", return_value="file") as image:
            _, path, _, result = BUSINESS.battle_power_process(1, 2, "123", 4, 42)
        self.assertEqual(path, "file")
        image.assert_called_once_with(dict(payload, roleid=42, GameSeq="123"))
        self.assertIs(result, payload)
        self.assertEqual(payload["roleid"], 99)
        self.assertNotIn("GameSeq", payload)

    def test_match_summary_shows_both_team_shares_and_rows_start_with_grade(self):
        me = {"basicInfo": {"roleId": 7, "roleName": "晚风吹过山岗"},
              "battleStats": {"killCnt": 12, "deadCnt": 11, "assistCnt": 20, "gradeGame": 14.5,
                              "totalHeroHurtCnt": 200, "totalBeheroHurtCnt": 750}}
        other = {"basicInfo": {"roleId": 8},
                 "battleStats": {"killCnt": 28, "totalHeroHurtCnt": 800, "totalBeheroHurtCnt": 250}}
        data = {"head": {"roleId": 7}, "blueRoles": [me, other],
                "redRoles": [{"basicInfo": {"roleId": 9}, "battleStats": {"totalBeheroHurtCnt": 4000}}]}
        with patch.object(UI.Card, "text", autospec=True) as text:
            BATTLE.BattleUIGenerator().render(data)
        calls = [c.args[1:5] for c in text.call_args_list]
        labels = {name: x for x, y, name, size in calls if y == 268}
        values = {x: (value, size) for x, y, value, size in calls if y == 213}
        self.assertEqual(values[labels["评分"]], ("14.5", 46))
        self.assertEqual([value for value, size in values.values() if size == 45], ["12", "11", "20"])
        self.assertEqual([values[labels[k]] for k in ("参团率", "输出占比", "承伤占比")],
                         [("80.0%", 36), ("20%", 36), ("75%", 36)])
        for top in (UI.HEADER, UI.HEADER + UI.CAP + 2 * UI.ROW + UI.GAP):
            headings = sorted((x, label) for x, y, label, size in calls
                              if y == top + UI.CAP / 2 and label in ("评分", "KDA", "经济", "输出", "承伤"))
            self.assertEqual([label for _, label in headings], ["评分", "KDA", "经济", "输出", "承伤"])

    def test_full_participation_fits_and_incomplete_totals_do_not_exceed_100_percent(self):
        player = {"basicInfo": {"roleId": 7}, "battleStats": {"killCnt": 10, "assistCnt": 14}}
        for total, expected in ((24, "100%"), (10, UI.MISSING)):
            data = {"head": {"roleId": 7}, "redRoles": [player], "redTeam": {"killCnt": total}}
            with self.subTest(kills=total), patch.object(UI.Card, "text", autospec=True) as text:
                BATTLE.BattleUIGenerator().render(data)
                x = next(c.args[1] for c in text.call_args_list if c.args[3] == "参团率")
                labels = [c.args[3] for c in text.call_args_list if c.args[1:3] == (x, 213)]
                self.assertEqual(labels, [expected])

    def test_new_evaluation_and_history_render_independent_images_of_the_same_match(self):
        def player(i):
            return {"basicInfo": {"roleId": i, "userId": i + 100, "roleName": str(i), "isGameAuth": False},
                    "heroBehavior": {}, "battleRecords": {"usedHero": {"heroName": "英雄", "heroIcon": ""}}}
        data = {"head": {"gameResult": True, "acntCamp": 1}, "redTeam": {"acntCamp": 1},
                "redRoles": [player(10)], "blueRoles": [player(20)]}
        with TemporaryDirectory() as tmp, patch.object(UI.files, "temp_path", tmp), \
             patch.object(FACADE, "fetch_battle", return_value=data), \
             patch.object(FACADE, "hero_matchup_process", return_value={}), \
             patch.object(FACADE, "wzry_get_official") as api:
            _, path, _, payload = BUSINESS.coplayer_process(1, 2, "345", 4, 10, {}, return_power_data=True)
            self.assertEqual(payload["roleid"], 10)
            saved = BUSINESS.BattlePowerHistory.image(payload)
            self.assertNotEqual(path, saved)
            self.assertEqual(Path(path).read_bytes(), Path(saved).read_bytes())
            api.assert_not_called()

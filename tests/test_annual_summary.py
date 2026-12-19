"""Offline, synthetic tests. No SDK, credentials, real nicknames or remote requests."""

import datetime as dt
import json
import unittest

from glorybond.features.game.annual_battles import match_book, mode_name
from glorybond.features.game.annual_summary import CN, carry_counts, season

LIMIT = dt.datetime(2026, 10, 13, 9, 45, tzinfo=CN)


def fixture(kind="regular"):
    rows = []
    pool = (
        ("174", "虞姬"),
        ("152", "王昭君"),
        ("171", "张飞"),
        ("107", "赵云"),
        ("111", "孙尚香"),
    )
    roster = (
        ("小岛", "501", "明世隐"),
        ("晚风", "178", "杨戬"),
        ("远山", "107", "赵云"),
        ("明天", "521", "海月"),
    )
    layout = [0, 0, 0, 1, 2, 0, 4, 2, 3]
    n = {
        "sparse": 1,
        "no_group": 8,
        "long": 45,
        "regular": 27,
        "few": 8,
        "mvp_tie": 12,
    }.get(kind, 27)
    for i in range(n):
        j = layout[i % 9] if kind != "sparse" else 4
        k, h = pool[j]
        t = dt.datetime(2026, 3, 8, 9, 0, tzinfo=CN) + dt.timedelta(minutes=20 * i)
        lane = (
            "发育路"
            if j in (0, 4)
            else "中路"
            if j == 1
            else "游走"
            if j == 2
            else "打野"
        )
        if kind == "roam":
            lane = "游走"
        group = (
            roster[:2]
            if kind == "few"
            else roster
            if kind not in ("sparse", "no_group")
            else ()
        )
        team = {
            name: {"icon": icon, "hero": hero, "mvp": False}
            for name, icon, hero in group
        }
        if kind == "mvp_tie":
            star = i in (0, 3, 4)
        else:
            star = j == 2
        win = kind == "long" or (i % 3 != 0 and kind != "sparse")
        rows.append(
            {
                "start": t,
                "start_s": int(t.timestamp()),
                "end_s": int(t.timestamp()) + 900,
                "hero": h,
                "icon": k,
                "seconds": 900,
                "score": 8.2 if kind != "sparse" else None,
                "assists": i,
                "deaths": 2,
                "kills": 3,
                "mvp": star,
                "outcome": "胜利" if win else "失败",
                "mode": "排位赛 五排",
                "lane": lane,
                "team": team,
                "mates": tuple(sorted(team)),
            }
        )
    return season("青禾", rows, LIMIT)


class TemplateTests(unittest.TestCase):
    def test_carry_wins_and_losses_reverse_the_owner_and_teammate(self):
        def game(won, mine, *grades):
            return {
                "outcome": "胜利" if won else "失败",
                "score": mine,
                "team": {"甲": {}, "乙": {}},
                "players": [
                    {"relation": "teammate", "name": name, "score": grade}
                    for name, grade in zip(["甲", "乙", None, None], grades)
                ]
                + [{"relation": "opponent", "name": None, "score": 16}],
            }

        counts = carry_counts(
            [
                game(True, 6, 10, 9, 8, 5),  # Fourth.
                game(True, 5, 10, 9, 8, 6),  # Fifth.
                game(False, 10, 5, 6, 9, 8),  # Both registered teammates count.
                game(False, 6, 10, 9, 8, 5),  # Reversed roles do not count.
                game(True, 10, 5, 6, 9, 8),
                game(True, 5, 9, 8, 10, 6),  # First is not a known teammate.
                game(False, 10, 8, 8, 9, 7),  # Tied for third.
                game(True, 5, 10, 9, 8, None),
                game(False, 10, 5, 6, 9),
                game(False, None, 5, 6, 9, 8),
            ]
        )
        self.assertEqual(
            counts, {("甲", "胜利"): 2, ("甲", "失败"): 1, ("乙", "失败"): 1}
        )
        tied = carry_counts([game(True, 5, 10, 10, 8, 9)])
        self.assertEqual(tied, {("甲", "胜利"): 1, ("乙", "胜利"): 1})

    def test_switched_player(self):
        d = fixture()
        s = d["sections"]
        self.assertEqual((d["title"], d["primary"]), ("年度战报", 3))
        self.assertEqual(s[1]["rows"][0]["name"], "虞姬")
        self.assertEqual(s[0]["first"]["mode"], "排位赛五排")
        self.assertEqual(s[0]["first"]["lane"], "发育路")
        self.assertEqual(s[3]["rows"][0]["common"], {"mode": "排位赛五排", "count": 27})
        self.assertEqual(s[1]["rows"][s[1]["winner"]]["name"], "张飞")
        self.assertNotIn("guess", s[6])
        self.assertEqual(s[10]["n"], 27)
        self.assertEqual(s[8]["coverage"], 1)
        self.assertEqual(len(s[8]["rows"]), 4)
        self.assertTrue(all(r["months"] == [0, 0, 27] + [0] * 9 for r in s[8]["rows"]))
        self.assertEqual(s[8]["rows"][0]["first"]["time"], "03.08 09:00")
        self.assertEqual(s[8]["rows"][0]["last"]["time"], "03.08 17:40")
        self.assertEqual((len(d["personal"]), len(d["shared"])), (5, 6))

    def test_book_only_exposes_verified_mates_and_known_party_size(self):
        self.assertEqual(mode_name("排位赛"), "排位赛")
        self.assertEqual(mode_name("排位赛  双排"), "排位赛双排")
        self.assertEqual(mode_name(" 巅峰赛 "), "巅峰赛")
        self.assertEqual(mode_name(None), "")
        me = {"relation": "self", "hero": "青", "name": "private-self"}
        mate = {"relation": "teammate", "hero": "蓝", "name": "同伴"}
        row = {
            "start": LIMIT,
            "mode": "排位赛 三排",
            "seconds": 960,
            "hero": "青",
            "outcome": "胜利",
            "_match": "private-id",
            "items": ["鞋"],
            "team": {"同伴": mate},
            "players": [
                me,
                mate,
                dict(mate, name="private-other"),
                dict(mate, name="private-rival", relation="opponent"),
            ],
        }
        book = match_book([row], {"private-id": [{"me": 1, "team": 35, "rival": 37}]})
        self.assertNotIn("private-", json.dumps(book))
        self.assertEqual(book["mode"], ["排位赛三排"])
        self.assertEqual(book["mate"], ["同伴"])
        self.assertEqual(set(book), {"games", "mode", "hero", "lane", "mate"})
        game = book["games"][0]
        self.assertEqual(game[:4], ["10.13 09:45", 0, 960, 1])
        self.assertEqual(game[10:], [[[0, 1]], 37])
        self.assertEqual(book["hero"], ["青", "蓝"])
        # Detail participants and gear belong to /battle-data, not the yearbook.
        row["players"].append(me)
        row["team"] = {}
        self.assertEqual(match_book([row])["games"][0][10:], [[], None])

    def test_unknown_grade_and_no_wins(self):
        d = fixture("sparse")
        self.assertNotIn(6, d["personal"])
        self.assertNotIn(5, d["shared"])
        self.assertEqual(d["sections"][0]["first"]["choices"], [])
        self.assertEqual(len(d["sections"][7]["rows"]), 3)
        self.assertEqual(d["summary"]["mates"], 0)

    def test_shared_scope(self):
        group = fixture("few")["sections"][10]
        self.assertFalse(group["full"])
        self.assertEqual(len(group["games"][0]["picks"]), 3)
        self.assertEqual(fixture("no_group")["shared"], [2])
        self.assertEqual(len(fixture("long")["sections"][6]["run"]), 45)
        self.assertTrue(fixture("mvp_tie")["sections"][1]["tied"])
        self.assertEqual(fixture("roam")["primary"], 1)

    def test_no_archive(self):
        with self.assertRaises(ValueError):
            season("测试", [], LIMIT)


if __name__ == "__main__":
    unittest.main()

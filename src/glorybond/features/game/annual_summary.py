"""Make a 2026 personal recap from the report's authorized, same-team archive projection."""

import datetime as dt
from collections import Counter, defaultdict
from statistics import mean

from glorybond.features.game.annual_battles import frequent_mode, mode_name
from glorybond.features.game.annual_questions import number

CN = dt.timezone(dt.timedelta(hours=8))
LANES = ("中路", "游走", "对抗路", "发育路", "打野")
TITLE = "年度战报"


def group(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    # Ties are settled by the first appearance, never by a lucky win rate.
    return sorted(
        groups.items(), key=lambda item: (-len(item[1]), item[1][0]["start_s"], item[0])
    )


def wins(rows):
    return sum(r["outcome"] == "胜利" for r in rows)


def simply(rows):
    return {
        "n": len(rows),
        "w": wins(rows),
        "days": len({r["start"].date() for r in rows}),
        "mvp": sum(r["mvp"] is True for r in rows),
    }


def summary(rows):
    grades = [float(r["score"]) for r in rows if r["score"] is not None]
    return dict(
        **simply(rows),
        score=round(mean(grades), 3) if grades else None,
        seconds=sum(int(r["seconds"]) for r in rows),
        heroes=len({r["icon"] for r in rows}),
        k=sum(r["kills"] for r in rows),
        d=sum(r["deaths"] for r in rows),
        a=sum(r["assists"] for r in rows),
        best=max(grades, default=None),
        mates=sum(bool(r["team"]) for r in rows),
    )


def named(rows, person=None):
    return group(rows, lambda r: str((r["team"][person] if person else r)["icon"]))


def stamp(r):
    return r["start"].strftime("%m.%d %H:%M")


def compact(r):
    return {
        "time": stamp(r),
        "mode": mode_name(r.get("mode")),
        "lane": r.get("lane"),
        "name": r["hero"],
        "icon": str(r["icon"]),
        "v": r["mvp"] is True,
        "won": r["outcome"] == "胜利",
        "k": r["kills"],
        "d": r["deaths"],
        "a": r["assists"],
        "duration": int(r["seconds"]),
        "score": float(r["score"]) if r["score"] is not None else None,
    }


def leader(rows):
    counts = Counter(key for r in rows for key in r["mates"])
    top = max(counts.values(), default=0)
    return {
        "n": sum(bool(r["team"]) for r in rows),
        "count": top,
        "common": frequent_mode(rows),
        "names": sorted(key for key, n in counts.items() if n == top),
    }


def streak(rows):
    best, run = [], []
    for r in rows:
        if r["outcome"] == "胜利":
            run.append(r)
        else:
            if len(run) > len(best):
                best = run
            run = []
    if len(run) > len(best):
        best = run
    return {
        "run": [dict(**compact(r), mates=list(r["mates"])) for r in best],
        "common": frequent_mode(best),
        "together": sum(bool(r["team"]) for r in best),
    }


def highlights(rows):
    tops = []
    for field, label, tab in [
        ("score", "最高评分", "评分"),
        ("kills", "最多击杀", "击杀"),
        ("assists", "最多助攻", "助攻"),
        ("seconds", "最长对局", "时长"),
    ]:
        r = max(
            (v for v in rows if v[field] is not None),
            key=lambda v: v[field],
            default=None,
        )
        if r is not None:
            tops.append(dict(**compact(r), label=label, tab=tab, field=field))
    return {"rows": tops}


def opening_quiz(rows, heroes):
    """Only offer questions with three distinct choices and one correct answer."""
    first = rows[0]

    def choices(answer, distractors, offset):
        wrong = list(dict.fromkeys(x for x in distractors if x != answer))
        if len(wrong) < 2:
            return []
        result = wrong[:2]
        result.insert(offset % 3, answer)
        return result

    early = [
        r["hero"]
        for r in rows
        if r["start"].month == first["start"].month and r["lane"] == first["lane"]
    ]
    card = compact(first)
    card["choices"] = choices(
        first["hero"],
        early + [h["name"] for h in heroes],
        first["start"].day + first["kills"],
    )
    return card


def calendar(roles):
    """Longest coverage first. Each endpoint is an actual game with this person."""

    def endpoint(r, who):
        p = r["team"][who]
        return dict(**compact(r), hero=r["hero"], other=p["hero"], partner=p["icon"])

    rows = []
    for who, games in roles.items():
        by_month = Counter(r["start"].month for r in games)
        rows.append(
            dict(
                name=who,
                months=[by_month[i] for i in range(1, 13)],
                coverage=len(by_month),
                first=endpoint(games[0], who),
                last=endpoint(games[-1], who),
                **simply(games),
            )
        )
    rows.sort(key=lambda r: (-r["coverage"], -r["days"], -r["n"], r["name"]))
    best = rows[0]["coverage"] if rows else 0
    return {
        "rows": [r for r in rows if r["coverage"] == best],
        "coverage": best,
        "title": "同队日历",
    }


def carry_counts(rows):
    """Win with a top teammate, or lose as the top player, with the other in fourth or fifth."""
    counts = Counter()
    for game in rows:
        mine = number(game.get("score"))
        teammates = [
            (p.get("name"), number(p.get("score")))
            for p in game.get("players", ())
            if p["relation"] == "teammate"
        ]
        if mine is None or len(teammates) != 4 or any(s is None for _, s in teammates):
            continue
        # Same rank convention as battle history. Unregistered teammates count
        # toward rank, and tied scores share the same place.
        scores = sorted([mine, *(s for _, s in teammates)], reverse=True)
        my_rank = scores.index(mine) + 1
        for name, score in teammates:
            if name not in game["team"]:
                continue
            rank = scores.index(score) + 1
            if game["outcome"] == "胜利" and rank == 1 and my_rank >= 4:
                counts[name, "胜利"] += 1
            elif game["outcome"] == "失败" and my_rank == 1 and rank >= 4:
                counts[name, "失败"] += 1
    return counts


def companions(rows):
    with_friends = [r for r in rows if r["mates"]]
    carries = carry_counts(with_friends)
    roles = defaultdict(list)
    for r in with_friends:
        for p in r["mates"]:
            roles[p].append(r)
    mates, pairs = [], []
    for person, games in sorted(
        roles.items(), key=lambda item: (-len(item[1]), item[0])
    ):
        icon, picks = named(games, person)[0]
        day, most = group(games, lambda r: r["start"].date())[0]
        teammates = [r["team"][person] for r in games]
        mates.append(
            dict(
                **simply(games),
                name=person,
                icon=icon,
                hero=picks[0]["team"][person]["hero"],
                heroN=len(picks),
                first=stamp(games[0])[:5],
                last=stamp(games[-1])[:5],
                peak=day.strftime("%m.%d"),
                peakN=len(most),
                peakWins=wins(most),
                late=sum(g["start"].hour < 6 for g in games),
                theirs=sum(g["mvp"] is True for g in teammates),
                carryWins=carries[person, "胜利"],
                carryLosses=carries[person, "失败"],
                seconds=sum(int(g["seconds"]) for g in games),
            )
        )
        _, matches = group(
            games, lambda r, buddy=person: (r["icon"], r["team"][buddy]["icon"])
        )[0]
        first = matches[0]
        other = first["team"][person]
        last = games[-1]
        peer = last["team"][person]
        pair = dict(
            **simply(matches),
            common=frequent_mode(matches),
            mate=person,
            hero=first["hero"],
            icon=first["icon"],
            other=other["hero"],
            partner=other["icon"],
            theirs=sum(g["team"][person]["mvp"] is True for g in matches),
            dates=sorted({stamp(g)[:5] for g in matches}),
        )
        month = Counter(r["start"].month for r in games)
        mates[-1].update(
            pair=pair,
            common=frequent_mode(games),
            months=[month[i] for i in range(1, 13)],
            latest=dict(
                **compact(last),
                other=peer["hero"],
                partner=peer["icon"],
                otherKDA=[peer.get(k) for k in ("kills", "deaths", "assists")],
            ),
        )
        if len(mates) <= 5:
            pairs.append(
                dict(**pair, results=[int(r["outcome"] == "胜利") for r in matches])
            )
    return dict(**simply(with_friends), rows=mates), pairs, calendar(roles)


def duo(rows, friends, pairs):
    if not pairs:
        return {"rows": [], "choice": [], "featured": 0}
    # Choose one frequent pairing per regular teammate, then surface an unusual record.
    pool = [i for i, p in enumerate(pairs) if p["n"] >= 5]
    featured = (
        max(pool, key=lambda i: (pairs[i]["w"] / pairs[i]["n"], pairs[i]["n"]))
        if pool
        else max(range(len(pairs)), key=lambda i: pairs[i]["n"])
    )
    b = pairs[featured]
    choice = []
    if b["n"] >= 3:
        counts = Counter(
            name
            for r in rows
            if r["icon"] == b["icon"]
            for name, info in r["team"].items()
            if info["icon"] == b["partner"]
        )
        others = [p["name"] for p in friends["rows"] if counts[p["name"]] != b["n"]]
        if len(others) >= 2:
            choice = others[:2]
            choice.insert((b["n"] + len(b["mate"])) % 3, b["mate"])
    return {"rows": pairs, "choice": choice, "featured": featured}


def lineup(rows):
    # An exact five-person lineup is never inferred from four player records.
    complete = [r for r in rows if len(r["mates"]) == 4]
    pool = complete or [r for r in rows if len(r["mates"]) >= 2]
    if not pool:
        return {"games": [], "names": []}
    groups = group(pool, lambda r: r["mates"])
    people, games = groups[0]
    team = []
    for r in games:
        participants = [r] + [r["team"][n] for n in people]
        team.append(
            dict(
                **compact(r),
                picks=[
                    {"name": p["hero"], "icon": p["icon"], "mvp": p["mvp"] is True}
                    for p in participants
                ],
            )
        )
    return dict(
        **simply(games),
        names=list(people),
        games=team,
        different=len(groups),
        all=len(pool),
        full=bool(complete),
    )


def season(name, records, through):
    if through.tzinfo is None:
        raise ValueError("Use a timezone-aware cutoff")
    through = through.astimezone(CN).replace(second=59, microsecond=999999)
    rows = sorted(
        (r for r in records if r["start"].year == 2026 and r["start"] <= through),
        key=lambda r: r["start_s"],
    )
    if not rows:
        raise ValueError("该角色在指定时间内没有可用战绩")
    if len({r["start_s"] for r in rows}) != len(rows):
        raise ValueError("开局时间重复，请检查归档去重")
    for r in rows:
        if (
            len(r["mates"]) > 4
            or set(r["mates"]) != set(r["team"])
            or name in r["mates"]
        ):
            raise ValueError("同队名单与归档不一致")
        if r["outcome"] not in ("胜利", "失败"):
            raise ValueError("存在未归类的赛果")
    full = summary(rows)
    heroes = []
    for code, games in named(rows):
        heroes.append(
            dict(
                name=games[0]["hero"],
                icon=code,
                common=frequent_mode(games),
                **summary(games),
                first=stamp(games[0])[:5],
                last=stamp(games[-1])[:5],
            )
        )
    heroes.sort(key=lambda h: (-h["n"], -h["w"], h["name"]))
    winner = max(range(len(heroes)), key=lambda i: heroes[i]["mvp"])
    hero = {
        "rows": heroes,
        "winner": winner,
        "tied": sum(x["mvp"] == heroes[winner]["mvp"] for x in heroes) > 1,
    }
    lanes = []
    for title in LANES:
        games = [r for r in rows if r["lane"] == title]
        best = named(games)
        lanes.append(
            dict(
                name=title,
                common=frequent_mode(games),
                **summary(games),
                favorites=[
                    {"name": v[0]["hero"], "icon": k, "n": len(v)}
                    for k, v in best
                    if len(v) == len(best[0][1])
                ],
            )
        )
    main = max(range(len(lanes)), key=lambda i: lanes[i]["n"])
    months = [[r for r in rows if r["start"].month == m] for m in range(1, 13)]
    chart = {
        "months": [[len(g), wins(g)] for g in months],
        "company": [leader(g) for g in months],
    }
    hours = [[r for r in rows if r["start"].hour == h] for h in range(24)]
    times = {
        "hours": [[len(g), sum(bool(r["team"]) for r in g)] for g in hours],
        "company": [leader(g) for g in hours],
    }
    counts = [sum(bool(r["team"]) for r in g) for g in hours]
    times["peak"] = max(range(24), key=lambda h: (counts[h], len(hours[h])))
    partners, pairs, more = companions(rows)
    pair = duo(rows, partners, pairs)
    party = lineup(rows)
    run = streak(rows)
    chart["first"] = opening_quiz(rows, heroes)
    modes = {
        "rows": [dict(name=m, **simply(g)) for m, g in group(rows, lambda r: r["mode"])]
    }
    sections = [
        chart,
        hero,
        {"rows": lanes},
        partners,
        times,
        modes,
        run,
        highlights(rows),
        more,
        pair,
        party,
    ]
    personal = [4, 1, 3] + ([6] if run["run"] else []) + [7]
    shared = ([5, 12, 10, 2] if partners["n"] else [2]) + (
        [11] if party["games"] else []
    )
    if more["rows"]:
        shared.append(8)
    return {
        "name": name,
        "year": "2026",
        "period": "01.01 — " + through.strftime("%m.%d"),
        "cutoff": through.strftime("%Y.%m.%d %H:%M"),
        "title": TITLE,
        "primary": main,
        "summary": full,
        "sections": sections,
        "personal": personal,
        "shared": shared,
    }

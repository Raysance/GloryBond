"""Compact match cards for one annual report. Never include account or match IDs."""

import re
from collections import Counter

from glorybond.features.game.annual_questions import number, positive


def mode_name(value):
    """The archive sometimes supplies a party size. A plain ranked label stays plain."""
    value = str(value or "").strip()
    return re.sub(r"^排位赛\s+(单排|双排|三排|五排)$", r"排位赛\1", value)


def frequent_mode(records):
    counts = Counter(mode_name(r["mode"]) for r in records if r.get("mode"))
    if not counts:
        return {}
    name, total = counts.most_common(1)[0]
    return {"mode": name, "count": total}


def match_book(records, evaluated=None):
    """Only keep what the list, filters and opponent quizzes actually use."""
    catalog = {key: {} for key in ("mode", "hero", "lane", "mate")}

    def index(key, value):
        if not value:
            return None
        table = catalog[key]
        return table.setdefault(value, len(table))

    games = []
    for row in records:
        levels = (evaluated or {}).get(row.get("_match"), ())
        rival = next((positive(p.get("rival")) for p in levels if p["me"]), None)
        games.append(
            [
                row["start"].strftime("%m.%d %H:%M"),
                index("mode", mode_name(row.get("mode"))),
                int(row["seconds"]),
                int(row["outcome"] == "胜利"),
                index("hero", row["hero"]),
                index("lane", row.get("lane")),
                *[number(row.get(k)) for k in ("mvp", "kills", "deaths", "assists")],
                [
                    [index("mate", name), index("hero", peer["hero"])]
                    for name, peer in row["team"].items()
                ],
                rival,
            ]
        )
    return {**{k: list(v) for k, v in catalog.items()}, "games": games}

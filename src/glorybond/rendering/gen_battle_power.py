"""Shared power, prediction and live lineup cards for QQ."""

import re

from glorybond.rendering import battle_cards as ui


LEVEL_X = 424
BEST_X = 1062
METRIC_SIZE = 26
METRICS = (
    ("power", "总战斗力", 550, ui.BLUE),
    ("hero", "英雄战力", 670, ui.TEAL),
    ("games", "英雄场次", 786, ui.PURPLE),
    ("mvp", "总MVP率", 902, ui.GOLD),
)
WIDE_METRICS = tuple((key, label, x, palette)
                     for (key, label, _, palette), x in zip(METRICS, (591, 765, 926, 1079)))

LINEUP_METRICS = (
    ("hero_power", "英雄战力", 556, ui.TEAL),
    ("games", "英雄场次", 787, ui.PURPLE),
    ("win_rate", "英雄胜率", 1020, ui.GOLD),
)


def _metrics(player):
    if not player.get("isAuth"):
        return {}
    games = ui.number(player.get("heroShowCnt"))
    if games is None:
        wins, losses = ui.number(player.get("winNum")), ui.number(player.get("loseNum"))
        if wins is not None and losses is not None:
            games = wins + losses
    total, mvps = ui.number(player.get("totalCnt")), ui.number(player.get("mvpCnt"))
    rate = mvps / total if total and mvps is not None else ui.number(player.get("mvpRate"))
    if total == 0 or (rate is not None and not 0 <= rate <= 1):
        rate = None
    return {"power": ui.number(player.get("powerNum")), "hero": ui.number(player.get("heroPower")),
            "games": games, "mvp": rate, "level": ui.number(player.get("singleLevel"))}


def _team_colors(levels):
    """A fixed left/right perspective with saturation driven by the relative gap."""
    left, right = levels
    if None in levels or left == right:
        return ((244, 246, 249),) * 2, (ui.NEUTRAL, ui.NEUTRAL)
    gap = abs(left - right) / (left + right)
    strength = .22 + .68 * min(1., gap / .25)
    corners = (ui.mix("#f4f6f9", "#a7eac5", strength), ui.mix("#f4f6f9", "#ffb5bb", strength))
    palettes = (ui.TEAL, ui.CORAL)
    return (corners, palettes) if left > right else (corners[::-1], palettes[::-1])


def _player_tint(level, mean, spread):
    if level is None:
        return (246, 247, 249)
    deviation = (level - mean) / spread if spread else 0.
    return ui.mix("#f7f9f9", "#c2f1d9" if deviation >= 0 else "#ffd6d8", abs(deviation))


def _header(card, levels, palettes, matchup, reversed_view, title):
    ours, theirs = levels
    card.text(58, 86, title, 56, ui.INK, 700)
    rate = ui.number(matchup.get("winRate"))
    count = ui.number(matchup.get("sampleMatches"))
    if rate is not None and 0 <= rate <= 1:
        caption = "对方英雄对位胜率" if reversed_view else "英雄对位胜率"
        card.text(951, 62, caption, 28, ui.TEXT, 540, "r")
        card.text(1139, 61, f"{rate:.1%}", 38, ui.INK, 650, "r")
        sample = f"近 30 天  ·  {count:,.0f} 局" if count is not None else "近 30 天"
        card.text(1138, 112, sample, 26, ui.GREY, 460, "r", 440)
    else:
        card.text(1138, 86, "英雄对位胜率  —", 26, ui.GREY, 460, "r")
    card.divider(154)
    card.text(61, 233, "我方", 30, palettes[0][0], 600)
    card.text(1138, 233, "对方", 30, palettes[1][0], 600, "r")
    for level, x, align in zip(levels, (146, 1054), ("l", "r")):
        label = f"{level:.1f}" if level is not None else ui.MISSING
        card.text(x, 231, label, 55 if len(label) <= 4 else 43, ui.INK, 650, align, 159)
    if None in levels:
        card.box(314, 225, 572, 15, "#dfe6ef", 7)
    else:
        split = 572 * ours / (ours + theirs)
        card.box(314, 225, max(0, split - 3), 15, palettes[0][1], 7)
        card.box(314 + split + 3, 225, max(0, 569 - split), 15, palettes[1][1], 7)


def _honor_label(card, tag, width=150):
    label = re.sub(r"\s*No\.\s*(\d+)\s*$", r"第\1名", tag)
    label = " ".join(label.split())[:128]
    for size in (20, 18, 16):
        font = card.font(size, 450)
        if font.getlength(label) <= width * ui.SCALE:
            return label, size
    # Region names may be long. Keep the district and the trailing rank legible.
    while label and font.getlength("…" + label) > width * ui.SCALE:
        label = label[1:]
    return "…" + label, 16


def _identity(card, player, y, image):
    tag = str(player.get("heroTag") or "").strip() if player.get("isAuth") else ""
    card.avatar(image, player.get("heroName"), 117, y + (46 if tag else 61), size=76)
    if tag:
        label, size = _honor_label(card, tag, width=132)
        card.text(117, y + 102, label, size, ui.TEXT, 450, "c", 132)
    name = player.get("nickname") or "未知玩家"
    if not player.get("isAuth"):
        card.text(188, y + 61, name, 30, ui.INK, ui.NAME_WEIGHT, limit=355)
        card.text(762, y + 61, "营地未授权" if player.get("isAuth") is False else "暂无资料",
                  25, ui.GREY, 480, "c")
        return
    rank = player.get("rankName") or ""
    stars, peak = ui.number(player.get("rankStar")), ui.number(player.get("peakScore"))
    if stars is not None:
        rank = f"{rank} {stars:g}星".strip()
    details = list(filter(None, [rank, f"巅峰 {peak:g}" if peak is not None else ""]))
    name_y, *offsets = ((61,), (41, 84), (29, 66, 99))[len(details)]
    size = 29 if card.font(29, ui.NAME_WEIGHT).getlength(str(name)) <= 170 * ui.SCALE else 27
    card.text(188, y + name_y, name, size, ui.INK, ui.NAME_WEIGHT, limit=174)
    for dy, line in zip(offsets, details):
        card.text(188, y + dy, line, 22, ui.GREY, 430, limit=174)


def _best_hero(card, player, y, images):
    name = player.get("maxHeroName")
    power = ui.number(player.get("maxHeroPower"))
    if not name or power is None or power < 0:
        card.text(BEST_X, y + 61, ui.MISSING, METRIC_SIZE, ui.GREY, 450, "c")
        return
    tag = str(player.get("maxHeroTag") or "").strip()
    cy = y + (47 if tag else 61)
    image = images.get(player.get("maxHeroAvatarUrl"))
    if image is not None:
        card.circle_image(image, BEST_X - 54, cy, 60)
        card.text(BEST_X + 35, cy, f"{power:,.0f}", METRIC_SIZE, ui.TEXT, 560, "c", 103)
    else:
        card.text(BEST_X, cy - 19, name, 23, ui.TEXT, 450, "c", 172)
        card.text(BEST_X, cy + 16, f"{power:,.0f}", METRIC_SIZE, ui.TEXT, 560, "c", 172)
    if tag:
        label, size = _honor_label(card, tag)
        card.text(BEST_X, y + 98, label, size, ui.GREY, 450, "c", 150)


def _personal_level(card, cy, level, scale, mean):
    if level is None:
        card.text(LEVEL_X, cy, ui.MISSING, 28, ui.GREY, 500, "c")
        return
    ink, fill = ui.TEAL if level >= mean else ui.CORAL
    card.gauge(LEVEL_X, cy + 1, scale.fraction(level), fill)
    label = f"{level:.1f}"
    card.text(LEVEL_X, cy + 4, label, 32 if len(label) <= 4 else 26, ink, 670, "c", 90)


def _label(key, value):
    if value is None:
        return ui.MISSING
    if key in ("mvp", "win_rate"):
        return f"{value:.1%}"
    return f"{value:,.0f}"


def _team_level(side):
    # Zero denotes a side without an evaluation. Compare at the displayed precision.
    value = ui.number((side or {}).get("level"))
    return (round(value, 1) or None) if value is not None and value > 0 else None


def _distribution(values):
    known = [value for value in values if value is not None]
    mean = sum(known) / len(known) if known else 0
    spread = max((abs(value - mean) for value in known), default=0)
    return mean, spread


def _heights(teams):
    return [ui.CAP + ui.ROW * max(1, len(team)) for team in teams]


def _draw_metrics(card, cy, fields, values, ranges, *, current, width=111, size=31):
    for key, _, x, palette in fields:
        value = values[key]
        card.metric(x, cy, ranges[key], value, _label(key, value), palette, me=current, width=width, size=size)


def render(data, images, *, prediction=False):
    players = data.get("players") or []
    teams = [[(p, _metrics(p)) for p in players if p.get("side") == side] for side in ("my", "op")]
    ranges = ui.columns([row for team in teams for _, row in team], [field[0] for field in METRICS])
    levels = [_team_level(data.get(key)) for key in ("mySide", "opSide")]
    role = str(data.get("roleid") or "")
    # The snapshot's matchup rate always describes the original side, even when viewing a rival.
    reversed_view = bool(role) and any(str(p.get("roleId") or "") == role for p, _ in teams[1])
    if reversed_view:
        teams.reverse()
        levels.reverse()
    heights = _heights(teams)
    corners, palettes = _team_colors(levels)
    card = ui.Card(ui.HEADER + sum(heights) + ui.GAP + ui.FOOT, corners=corners)
    _header(card, levels, palettes, data.get("matchup") or {}, reversed_view,
            "对局预言" if prediction else "对局底蕴")
    personal = [v.get("level") for team in teams for _, v in team]
    mean, spread = _distribution(personal)
    scale = ui.Column.from_values(personal)
    best = [p for team in teams for p, values in team if values and p.get("maxHeroName")]
    metrics = METRICS if best else WIDE_METRICS
    headings = [(LEVEL_X, "底蕴")] + [(x, label) for _, label, x, _ in metrics]
    if best:
        headings.append((BEST_X, "上榜最高战力" if all(p.get("titledOnly") for p in best) else "最高战力英雄"))
    y = ui.HEADER
    for i, team in enumerate(teams):
        # Stable order within ties and missing entries, without reordering the source snapshot.
        team.sort(key=lambda entry: ui.descending(entry[1].get("level")))
        rows = [
            ui.Row(ui.ROW, _player_tint(values.get("level"), mean, spread), card.is_member(p),
                   i == 0 and bool(role) and role == str(p.get("roleId") or ""))
            for p, values in team
        ]
        card.team(y, i, headings if team else (), rows, palette=palettes[i], heading_size=23 if best else 25)
        count = sum(values.get("level") is not None for _, values in team)
        if count < len(team):
            card.text(190, y + ui.CAP / 2, f"计入 {count} 人", 24, ui.GREY, 480)
        for j, (player, values) in enumerate(team):
            top = y + ui.CAP + j * ui.ROW
            _identity(card, player, top, images.get(player.get("heroAvatarUrl")))
            if values:
                _personal_level(card, top + ui.ROW / 2, values["level"], scale, mean)
                _draw_metrics(card, top + ui.ROW / 2, metrics, values, ranges, current=rows[j].current,
                              width=92 if best else 111, size=METRIC_SIZE if best else 28)
                if best:
                    _best_hero(card, player, top, images)
        y += heights[i] + ui.GAP
    return card.finish(None if prediction else data.get("GameSeq", data.get("gameSeq")))


def render_lineup(teams, images, *, labels, map_name):
    """Live data has no evaluated power. Keep the camp order and compare only observed fields."""
    heights = _heights(teams)
    y = 164
    card = ui.Card(y + sum(heights) + ui.GAP + ui.FOOT, corners=((230, 239, 250), (243, 239, 248)))
    card.text(58, 86, "本局双方阵容", 56, ui.INK, 700)
    if map_name:
        card.text(1138, 86, map_name, 32, ui.TEXT, 560, "r", 650)

    players = [player for team in teams for player in team]
    mean, spread = _distribution(p["score"] for p in players)
    ranges = ui.columns(players, [field[0] for field in LINEUP_METRICS])
    headings = [(x, label) for _, label, x, _ in LINEUP_METRICS]
    for i, team in enumerate(teams):
        rows = [ui.Row(ui.ROW, _player_tint(p["score"], mean, spread), p["is_member"], p["is_target"])
                for p in team]
        card.team(y, i, headings if team else (), rows, label=labels[i])
        for j, player in enumerate(team):
            cy = y + ui.CAP + (j + .5) * ui.ROW
            card.avatar(images.get(player["hero_icon"]), player["hero_name"], 101, cy)
            avatar = images.get(player["role_icon"])
            if avatar is not None:
                card.dot(133, cy + 28, 19, "white")
                card.circle_image(avatar, 133, cy + 28, 33)
            card.text(164, cy, player["name"] or ui.MISSING, 31, ui.INK, ui.NAME_WEIGHT, limit=270)
            _draw_metrics(card, cy, LINEUP_METRICS, player, ranges, current=rows[j].current, width=165)
        y += heights[i] + ui.GAP
    return card.finish(None)

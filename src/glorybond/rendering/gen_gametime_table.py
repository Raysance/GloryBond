"""QQ playtime ranking and per-game breakdown on the shared match canvas."""

import re
from dataclasses import dataclass

from glorybond.rendering import battle_cards as ui
from glorybond.rendering import emoji_renderer
from glorybond.storage import files


HOK = "王者荣耀"
TOTAL_X, SHARE_X = 425, 610
PLAYER_HEIGHT = 94
DETAIL_LINE = 38
PLATFORMS = (("honor_of_kings", HOK, 811, ui.TEAL), ("steam", "Steam", 1045, ui.BLUE))
GAME_X, GAME_WIDTH = 124, 288
GAME_SIZE = 25
LEGEND_WIDTH = 268
LEGEND_SIZE = 23
MAX_SLICES = 8
GAME_COLORS = (
    ui.TEAL[1], ui.BLUE[1], ui.PURPLE[1], ui.GOLD[1], ui.CORAL[1],
    "#48b1cb", "#dc87b4", "#8497ae",
)
MEDALS = (
    ("#efae38", "#ffedb8", "#985a08"),
    ("#9babbe", "#edf3fc", "#50627d"),
    ("#da9168", "#ffe4d0", "#a45028"),
)


def merge_gametime_rows(rows, sameuser, namenick=None):
    """Merge per-account gametime rows into main accounts by sameuser mapping.

    rows: [{"realname": str, "total": float, "games": {game: hours}}]
    sameuser: {main: [alias1, alias2, ...]}
    namenick: optional nickname dict for display

    Returns: [{"player": str, "subs": [str], "total": float, "games": {game: hours}}]
    """
    namenick = namenick or {}

    alias_to_main = {}
    main_to_aliases = {}
    if isinstance(sameuser, dict):
        for main, aliases in sameuser.items():
            if not isinstance(aliases, list):
                continue
            main_to_aliases[main] = list(aliases)
            for a in aliases:
                alias_to_main[a] = main

    merged = {}
    main_sub_totals = {}
    for row in rows:
        realname = row.get("realname")
        if not realname:
            continue
        main = alias_to_main.get(realname, realname)
        if main not in merged:
            merged[main] = {"main": main, "total": 0.0, "games": {}}
            main_sub_totals[main] = {}
        merged[main]["total"] += float(row.get("total") or 0)
        main_sub_totals[main][realname] = main_sub_totals[main].get(realname, 0.0) + float(row.get("total") or 0)
        games = row.get("games") or {}
        for g, v in games.items():
            merged[main]["games"][g] = merged[main]["games"].get(g, 0.0) + float(v or 0)

    out = []
    for main, item in merged.items():
        aliases = main_to_aliases.get(main, [])
        subs = []
        for a in aliases:
            if a == main:
                continue
            if a not in alias_to_main:
                continue
            h = main_sub_totals.get(main, {}).get(a, 0.0)
            subs.append(f"({namenick.get(a, a)} {round(h, 1)}h)")
        out.append(
            {
                "player": namenick.get(main, main),
                "subs": subs,
                "total": item.get("total", 0.0),
                "games": item.get("games") or {},
            }
        )
    out.sort(key=lambda x: x.get("total", 0), reverse=True)
    return out


def _hours(value):
    if not value:
        return ui.MISSING
    return "<0.1" if value < .05 else f"{value:.1f}"


def _width(value, face):
    return sum(face.getlength(s) if kind == "text" else face.size
               for kind, s in emoji_renderer.iter_simple_emoji(value)) / ui.SCALE


def _label(card, x, cy, value, size, weight, color, width):
    """Reserve one em per emoji when fitting a name to the column."""
    label = " ".join(str(value).split())[:128]
    if all(ord(ch) <= 0xffff for ch in label):
        card.text(x, cy, label, size, color, weight, limit=width)
        return
    face = card.font(size, weight)
    if _width(label, face) > width:
        while label and _width(label + "…", face) > width:
            label = label[:-1]
        label += "…"
    _, top, _, bottom = face.getbbox("时")
    emoji_renderer.draw_text_with_emoji(
        card.image, (x * ui.SCALE, cy * ui.SCALE - (top + bottom) / 2),
        label, face, color, face.size, "resources/wzry_images/tmp/twemoji",
    )


def _header(card, title, counts, total, platforms, icon):
    period = re.fullmatch(r"最近(\d+)天游戏时长排行", title)
    heading = "时长排行" if period or title == "游戏时长排行" else title
    x = 58
    if icon is not None:
        ui.app_icon(card, icon, x, 72, 76)
        x += 99
    card.text(x, 72, heading, 56, ui.INK, 700, limit=595)
    if period:
        days = period[1]
        if len(platforms) == 1:
            window = f"近 {days} 天" if platforms[0][1] == HOK else "近 14 天"
        else:
            window = "近 14 天" if days == "14" else f"王者近 {days} 天 · Steam 近 14 天"
        card.box(x + 254, 54, 2, 36, "#c1d3de")
        card.text(x + 284, 72, window, 29 if len(window) < 10 else 24, ui.TEXT, 500, limit=395)
    players, games = counts
    card.text(1138, 49, f"合计  {_hours(total)} 小时", 37, ui.INK, 650, "r")
    card.text(1138, 96, f"{players} 位玩家  ·  {games} 款游戏", 26, ui.GREY, 460, "r")


def _rank(card, rank, cy):
    x = 91
    if rank > len(MEDALS):
        card.text(x, cy, rank, 32, ui.GREY, 560, "c")
        return
    rim, inside, ink = MEDALS[rank - 1]
    for sign in (-1, 1):
        ribbon = [ui._points(x + sign * dx, cy + dy) for dx, dy in
                  ((1, 13), (19, 6), (26, 33), (15, 29), (8, 37))]
        card.draw.polygon(ribbon, fill=rim)
    card.dot(x, cy - 5, 27, rim)
    card.dot(x, cy - 5, 23, inside)
    card.text(x, cy - 5, rank, 31, ink, 750, "c")


def _identity(card, row, rank, cy):
    _rank(card, rank, cy)
    name_y = cy - 17 * len(row["subs"])
    _label(card, 147, name_y, row["player"], 33, 540, ui.INK, 202)
    for j, sub in enumerate(row["subs"]):
        y = name_y + 36 + j * 31
        name, _, hours = sub.removeprefix("(").removesuffix(")").rpartition(" ")
        if not name:
            _label(card, 147, y, hours, 23, 450, ui.GREY, 208)
            continue
        face = card.font(23, 450)
        available = 198 - _width(hours, face)
        _label(card, 147, y, name, 23, 450, ui.GREY, available)
        card.text(157 + min(available, _width(name, face)), y, hours, 23, ui.GREY, 450)


def _players(card, top, rows, totals, platforms):
    ranges = ui.columns(rows, totals)
    bands = []
    accent = "#cdf3e5" if totals["honor_of_kings"] else "#dcecff"
    for row in rows:
        tint = ui.mix("#f7fafd", accent, ranges["total"].fraction(row["total"]))
        bands.append(ui.Row(row["height"], tint, False, False))
    single = len(platforms) == 1
    _, name, _, palette = platforms[0]
    total_x, share_x = (525, 904) if single else (TOTAL_X, SHARE_X)
    single_label = "王者荣耀时长" if name == HOK else "Steam 时长"
    headings = [(total_x, single_label if single else "总时长"), (share_x, "全榜占比")]
    if not single:
        headings.extend((x, title) for _, title, x, _ in platforms)
    card.team(top, 0, headings, bands, label="玩家", palette=palette)
    y = top + ui.CAP
    for rank, row in enumerate(rows, 1):
        cy = y + row["height"] / 2
        _identity(card, row, rank, cy)
        hours = row["total"]
        card.gauge(total_x, cy, ranges["total"].fraction(hours), ui.PURPLE[1], radius=38, stroke=5)
        number = _hours(hours)
        size = 28 if len(number) <= 4 else 23 if len(number) == 5 else 19
        card.text(total_x, cy + 2, number, size, ui.PURPLE[0], 660, "c", 68)
        share = hours / totals["total"]
        if single:
            card.box(682, cy - 6, 300, 12, "#eaf0f5", 6)
            card.box(682, cy - 6, 300 * share, 12, palette[1], min(6, 150 * share))
            card.text(1135, cy, f"{share:.1%}", 33, ui.TEXT, 540, "r")
        else:
            card.text(share_x, cy, f"{share:.1%}", 33, ui.TEXT, 540, "c")
            for key, _, x, colors in platforms:
                value = row[key]
                card.metric(x, cy, ranges[key], value, _hours(value), colors, width=164, size=33)
        y += row["height"]
    return y


@dataclass
class Game:
    name: str
    lines: list[str]
    legend: list[str]
    players: list[tuple[str, float]]
    total: float

    @property
    def height(self):
        return max(82, 32 * len(self.lines) + 20, DETAIL_LINE * ((len(self.players) + 1) // 2) + 22)


def _game_lines(name, font, width):
    """Break long names at words, falling back to characters for CJK and long tokens."""
    lines, line = [], ""
    for word in str(name).split():
        candidate = (line + " " + word).strip()
        if _width(candidate, font) <= width:
            line = candidate
            continue
        if line:
            lines.append(line)
        line = ""
        for ch in word:
            if _width(line + ch, font) > width:
                lines.append(line)
                line = ""
            line += ch
    return lines + [line]


def _games(rows, games, steam_players=None):
    font = files.daily_report_font(GAME_SIZE * ui.SCALE, 530)
    legend_font = files.daily_report_font(LEGEND_SIZE * ui.SCALE, 500)
    details = []
    for game in games:
        if steam_players is not None and game != HOK:
            players = list(steam_players.get(game, ()))
        else:
            players = [(row["player"], row["games"][game]) for row in rows if row["games"].get(game)]
        if players:
            players.sort(key=lambda pair: pair[1], reverse=True)
            details.append(Game(game, _game_lines(game, font, GAME_WIDTH),
                                _game_lines(game, legend_font, LEGEND_WIDTH),
                                players, sum(h for _, h in players)))
    return sorted(details, key=lambda g: g.total, reverse=True)


def _distribution_games(games):
    """Keep up to eight slices without collapsing any individual game in the details."""
    if len(games) <= MAX_SLICES:
        return games
    split = MAX_SLICES - 1
    rest = games[split:]
    label = f"其他（{len(rest)} 款）"
    return games[:split] + [Game(label, [], [label], [], sum(game.total for game in rest))]


def _legend_rows(games):
    for i in range(0, len(games), 2):
        pair = games[i:i + 2]
        yield pair, 54 + 32 * (max(len(g.legend) for g in pair) - 1)


def _game_icon(card, image, x, cy, size):
    if image is not None:
        ui.app_icon(card, image, x, cy, size)
        return
    # A neutral group of tiles also works for a game with no public artwork.
    card.box(x, cy - size / 2, size, size, "#e1e8f1", size * .22)
    for dx in (.21, .53):
        for dy in (-.29, .03):
            card.box(x + size * dx, cy + size * dy, size * .26, size * .26, "#8294ae", 2)


def _distribution(card, games, total, icons):
    """The bar and legend share the same order and unrounded game totals."""
    start = 60
    gap = 3
    available = 1080 - gap * (len(games) - 1)
    for i, game in enumerate(games):
        width = available * game.total / total
        card.box(start, 138, width, 22, GAME_COLORS[i], min(8, width / 2))
        start += width + gap
    top = 176
    for i, (pair, height) in enumerate(_legend_rows(games)):
        cy = top + height / 2
        for j, game in enumerate(pair):
            x = 60 + j * 570
            _game_icon(card, icons.get(game.name) if game.players else None, x, cy, 40)
            card.dot(x + 36, cy + 16, 10, "white")
            card.dot(x + 36, cy + 16, 7.5, GAME_COLORS[i * 2 + j])
            for line, value in enumerate(game.legend):
                _label(card, x + 54, cy + 32 * (line - (len(game.legend) - 1) / 2),
                       value, LEGEND_SIZE, 500, ui.TEXT, LEGEND_WIDTH)
            hours = _hours(game.total)
            card.text(x + 413, cy, hours + " h", 23 if len(hours) <= 5 else 19, ui.GREY, 470, "r")
            share = game.total / total
            label = "<0.1%" if share < .0005 else f"{share:.1%}"
            card.text(x + 510, cy, label, 26, ui.INK, 620, "r")
        top += height


def _details(card, top, games, icons):
    scale = ui.Column.from_values(g.total for g in games)
    bands = [ui.Row(g.height, (238, 245, 255), False, False) for g in games]
    card.team(top, 0, [(502, "合计"), (874, "Steam 昵称与时长")], bands, label="Steam 明细", palette=ui.BLUE)
    y = top + ui.CAP
    for i, game in enumerate(games):
        if i:
            card.divider(y)
        cy = y + game.height / 2
        _game_icon(card, icons.get(game.name), 64, cy, 48)
        for j, line in enumerate(game.lines):
            _label(card, GAME_X, cy + 32 * (j - (len(game.lines) - 1) / 2),
                   line, GAME_SIZE, 530, ui.INK, GAME_WIDTH)
        card.metric(502, cy, scale, game.total, _hours(game.total), ui.BLUE, width=150, size=33, scale=.9)
        first_y = cy - DETAIL_LINE / 2 * ((len(game.players) - 1) // 2)
        for j, (name, hours) in enumerate(game.players):
            x, line_y = 633 + 270 * (j % 2), first_y + DETAIL_LINE * (j // 2)
            if j % 2:
                card.box(x - 21, line_y - 13, 2, 26, "#d9e4ef")
            _label(card, x, line_y, name, 26, 480, ui.TEXT, 143)
            card.text(x + 230, line_y, _hours(hours), 26, ui.BLUE[0], 570, "r", 80)
        y += game.height


def render(rows, games, title, icons=None, steam_players=None):
    """Group small games only in the overview and retain the merged player order."""
    icons = icons or {}
    players = []
    for row in rows:
        times = row["games"]
        steam = sum(hours for game, hours in times.items() if game != HOK)
        subs = row.get("subs") or []
        players.append({**row, "honor_of_kings": times.get(HOK) or None, "steam": steam or None,
                        "subs": subs, "height": max(PLAYER_HEIGHT, 60 + 31 * len(subs))})
    totals = {key: sum(row[key] or 0 for row in players) for key in ("total", "honor_of_kings", "steam")}
    platforms = [p for p in PLATFORMS if totals[p[0]]]
    if not platforms:
        card = ui.Card(300 + ui.FOOT)
        card.text(58, 86, title, 56, ui.INK, 700, limit=1080)
        card.box(28, 172, ui.WIDTH - 56, 128, "white", 30)
        card.text(600, 236, "暂无可用的时长记录", 30, ui.GREY, 500, "c")
        return card.finish(None)
    ranked_games = _games(players, games, steam_players)
    distribution = _distribution_games(ranked_games)
    details = [game for game in ranked_games if game.name != HOK]
    top = 144
    if len(distribution) > 1:
        top = 195 + sum(height for _, height in _legend_rows(distribution))
    height = top + ui.CAP + sum(row["height"] for row in players)
    if details:
        height += ui.GAP + ui.CAP + sum(g.height for g in details)
    card = ui.Card(height + ui.FOOT, corners=((202, 243, 229), (216, 232, 255)))
    icon = icons.get(ranked_games[0].name) if len(ranked_games) == 1 else None
    _header(card, title, (len(players), len(ranked_games)), totals["total"], platforms, icon)
    if len(distribution) > 1:
        _distribution(card, distribution, totals["total"], icons)
    bottom = _players(card, top, players, totals, platforms)
    if details:
        _details(card, bottom + ui.GAP, details, icons)
    card.text(1147, height + ui.FOOT / 2, "时长单位为小时", 22, ui.GREY, 430, "r")
    return card.finish(None)


def gen(rows, games, save_path: str, title: str = "游戏时长排行", *, icons=None, steam_players=None):
    image = render(rows, games, title, icons, steam_players)
    files.save_pil_image(image, save_path, format="PNG")
    return save_path

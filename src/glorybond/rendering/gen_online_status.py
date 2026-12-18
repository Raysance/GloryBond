"""QQ presence snapshot, drawn from the same player groups as the text reply."""

from PIL import Image, ImageDraw, ImageOps

from glorybond.rendering import battle_cards as ui

GREEN = "#10866e"
BLUE = "#386baf"
OUTPUT_WIDTH = 800
TOP, TITLE, ROW, PAD = 156, 118, 144, 16
MATCH_ROW = 124
AVATAR_X, NAME_X, ICON_X = 124, 192, 1068
MATCH_X, GAME_RIGHT = 684, 986
MATCH_WIDTH = 334
GROUP_X = 952
GROUP_COLOR = "#31a78e"


def _app_icon(card, image, left, cy, size):
    side = size * ui.SCALE
    mask = Image.new("L", (side, side))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), round(side * .22), fill=255)
    icon = ImageOps.fit(image, mask.size, method=Image.Resampling.LANCZOS)
    card.image.paste(icon, ui._points(left, cy - size / 2), mask)


def _panel(card, top, rows, icon, *, steam=False):
    height = TITLE + rows * ROW + PAD
    card.box(32, top, ui.WIDTH - 64, height, "white", 36)
    cy = top + TITLE / 2
    color = BLUE if steam else GREEN
    if icon is not None:
        _app_icon(card, icon, 80, cy, 72)
    card.text(174 if icon is not None else 80, cy, "Steam" if steam else "王者荣耀", 44, ui.INK, 690)
    card.text(998, cy, rows, 42, color, 660, "r")
    card.text(1011, cy, "人在线", 34, ui.GREY, 480)
    card.box(80, top + TITLE, 1040, 2, ui.LINE)
    return top + TITLE


def _player(card, player, y, images, *, width, second_line=False):
    rank = player.get("job") or ""
    avatar = images.get(player.get("avatar"))
    if avatar is not None:
        card.circle_image(avatar, AVATAR_X, y, 88)
    else:
        card.dot(AVATAR_X, y, 44, "#edf2f7")
        card.dot(AVATAR_X, y - 12, 12, "#90a4bb")
        card.box(AVATAR_X - 22, y + 4, 44, 18, "#90a4bb", 9)
    card.text(NAME_X, y - 23 if rank or second_line else y, player["name"] or "未知玩家",
              39, ui.INK, 570, limit=width)
    if rank:
        card.text(NAME_X, y + 27, rank, 30, ui.GREY, 450, limit=width)


def _match(card, match, top, images):
    players = match["players"]
    cy = top + len(players) * ROW / 2
    duration = match.get("duration")
    elapsed = f"{duration} 分钟" if str(duration).strip().isdigit() else ""
    mode = str(match.get("mode") or "游戏中")[:128]
    mode_width = card.font(36, 610).getlength(mode) / ui.SCALE
    size = 36 if mode_width <= MATCH_WIDTH else 31
    mode_y = cy - 23 if elapsed else cy
    card.text(MATCH_X, mode_y, mode, size, ui.TEXT, 610, "c", MATCH_WIDTH)
    if elapsed:
        card.text(MATCH_X, mode_y + 50, elapsed, 31, ui.GREY, 490, "c", MATCH_WIDTH)

    # Reserve the full centre column for long modes, but let names use spare space.
    elapsed_width = card.font(31, 490).getlength(elapsed) / ui.SCALE
    name_width = MATCH_X - NAME_X - 36 - min(MATCH_WIDTH, max(elapsed_width, mode_width)) / 2
    # Tighter rows within a match leave space on both sides of its boundary.
    span = (len(players) - 1) * MATCH_ROW
    first_y = cy - span / 2
    card.box(GROUP_X - 3, first_y - 30, 6, span + 60, GROUP_COLOR, 3)
    for i, player in enumerate(players):
        y = first_y + i * MATCH_ROW
        _player(card, player, y, images, width=name_width)
        hero = images.get(player.get("icon"))
        if hero is not None:
            card.circle_image(hero, ICON_X, y, 96)
        else:
            card.text(ICON_X, y, "—", 35, ui.GREY, 460, "c")


def _steam_row(card, user, y, images):
    game = user.get("game") or ("游戏中" if user.get("appid") else "")
    detail = user.get("detail")
    label = user.get("group_label")
    span = user.get("group_span", 1)
    if span > 1:
        card.box(1002, y - 30, 6, (span - 1) * ROW + 60, BLUE, 3)
    _player(card, user, y, images, width=350 if game else 700, second_line=bool(detail))
    if not game:
        card.text(1110, y, "在线", 35, ui.GREY, 490, "r")
        return
    art = images.get(user.get("icon"))
    right = GAME_RIGHT if span != 1 else 1110
    if art is not None:
        _app_icon(card, art, ICON_X - 44, y, 88)
        right = GAME_RIGHT
    title = " ".join(game.split())[:128]
    width = right - 574
    if detail or label:
        size = 35 if card.font(35, 530).getlength(title) <= width * ui.SCALE else 31
        card.text(right, y - 23, title, size, BLUE, 530, "r", width)
        detail_width = right - NAME_X
        if label:
            card.text(right, y + 27, label, 30, BLUE, 510, "r")
            detail_width -= card.font(30, 510).getlength(label) / ui.SCALE + 32
        if detail:
            card.text(NAME_X, y + 27, detail, 30, ui.GREY, 450, limit=detail_width)
        return
    if card.font(35, 530).getlength(title) <= width * ui.SCALE:
        card.text(right, y, title, 35, BLUE, 530, "r", width)
        return
    # Prefer a word boundary, but allow two lines for unspaced CJK names as well.
    font = card.font(31, 530)
    split = next((i for i in range(1, len(title) + 1)
                  if font.getlength(title[:i]) > width * ui.SCALE), len(title) + 1) - 1
    if split == len(title):
        card.text(right, y, title, 31, BLUE, 530, "r", width)
        return
    space = title.rfind(" ", 0, split + 1)
    if space > split // 2:
        split = space
    card.text(right, y - 21, title[:split], 31, BLUE, 530, "r", width)
    card.text(right, y + 21, title[split:], 31, BLUE, 530, "r", width)


def render(matches, idle, steam, images, *, platform_icons, checked, friends_only=False, partial=False):
    players = sum(len(m["players"]) for m in matches) + len(idle)
    notes = [text for show, text in ((friends_only, "只跟踪王者好友"), (partial, "部分状态未获取")) if show]
    sections = [n for n in (players, len(steam)) if n]
    height = TOP + sum(TITLE + n * ROW + PAD + ui.GAP for n in sections)
    if not sections:
        height += 210
    if notes:
        height += 54
    card = ui.Card(height + 8, corners=((206, 244, 230), (220, 234, 255)))
    card.dot(87, 81, 27, "#b6e8d6")
    card.dot(87, 81, 15, GREEN)
    card.text(138, 80, "在线状态", 60, ui.INK, 720)
    card.text(1132, 82, checked, 35, "#536881", 500, "r")
    top = TOP
    if not sections:
        card.box(32, top, ui.WIDTH - 64, 182, "white", 36)
        card.text(600, top + 91, "暂无玩家在线", 39, ui.GREY, 500, "c")
        top += 210
    if players:
        y = _panel(card, top, players, platform_icons.get("honor_of_kings"))
        for match in matches:
            _match(card, match, y, images)
            y += len(match["players"]) * ROW
        for player in idle:
            _player(card, player, y + ROW / 2, images, width=700)
            card.text(1110, y + ROW / 2, player.get("status") or "在线", 35, ui.GREY, 490, "r")
            y += ROW
        top = y + PAD + ui.GAP
    if steam:
        y = _panel(card, top, len(steam), platform_icons.get("steam"), steam=True)
        for user in steam:
            _steam_row(card, user, y + ROW / 2, images)
            y += ROW
        top = y + PAD + ui.GAP
    if notes:
        card.text(1120, top + 14, "  ·  ".join(notes), 28, ui.GREY, 470, "r")
    # Keep shared layout coordinates and downsample directly to the QQ image size.
    output_height = round(card.height * OUTPUT_WIDTH / ui.WIDTH)
    return card.image.resize((OUTPUT_WIDTH, output_height), Image.Resampling.LANCZOS)

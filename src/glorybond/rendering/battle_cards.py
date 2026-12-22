"""Shared light QQ match cards. Each render owns its canvas, fonts and column scales."""

from dataclasses import dataclass
from math import cos, isfinite, radians, sin

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageOps

from glorybond.config import settings
from glorybond.storage import files


INK = "#1d2939"
TEXT = "#374558"
GREY = "#68788c"
LINE = "#e5ebf1"
TEAM = ("#346fcb", "#c65a69")
DOT = ("#699ef2", "#f28c97")
ROW = 122
CAP = 86
HEADER = 322
GAP = 24
FOOT = 76
WIDTH = 1200
SCALE = 2
MISSING = "—"
NAME_WEIGHT = 460

TEAL = ("#006e61", "#35b69e")
GOLD = ("#9b610b", "#e8ab43")
BLUE = ("#195eb9", "#6098ee")
ROSE = ("#bc405c", "#f37f93")
PURPLE = ("#6450b8", "#9f8adc")
CORAL = ("#ba414f", "#ef7880")
NEUTRAL = ("#627084", "#bcc6d1")


def number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return value if isfinite(value) else None


def mix(a, b, fraction):
    return tuple(round(x + (y - x) * fraction)
                 for x, y in zip(ImageColor.getrgb(a), ImageColor.getrgb(b)))


@dataclass(frozen=True)
class Column:
    """Color tracks the observed range. Bar length always starts at zero."""

    low: float
    high: float

    @classmethod
    def from_values(cls, values):
        known = [v for v in values if v is not None]
        return cls(min(known), max(known)) if known else cls(0, 0)

    def fraction(self, value):
        if value is None or self.high <= 0:
            return 0
        return max(0, min(1, value / self.high))

    def intensity(self, value):
        if value is None:
            return 0
        return (value - self.low) / (self.high - self.low) if self.high > self.low else .5

    def colors(self, value, palette):
        if value is None:
            return GREY, None, 450
        t = self.intensity(value)
        shade = (mix("#627084", "#344252", t / .3) if t < .3
                 else mix("#344252", palette[0], min(1, (t - .3) / .64)))
        fill = mix("#b4c4d7", palette[1], min(1, .32 + t * .7))
        return shade, fill, 650 if t >= .63 else 500


def columns(rows, keys):
    return {key: Column.from_values(row.get(key) for row in rows) for key in keys}


def descending(value):
    """Stable numeric order, keeping observed zero ahead of missing values."""
    return value is None, -value if value is not None else 0


def member_lookup():
    """Capture the configured IDs once. Watch projections only retain a boolean."""
    from glorybond.config.players import member_resolver

    resolve = member_resolver(settings.userlist, settings.roleidlist,
                              lambda key: settings.player_enabled(key, "ai_chat"))

    def matches(identity):
        return resolve(identity) is not None

    return matches


def _points(*args):
    return tuple(round(n * SCALE) for n in args)


def app_icon(card, image, left, cy, size):
    side = size * SCALE
    mask = Image.new("L", (side, side))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), round(side * .22), fill=255)
    icon = ImageOps.fit(image, mask.size, method=Image.Resampling.LANCZOS)
    card.image.paste(icon, _points(left, cy - size / 2), mask)


@dataclass(frozen=True)
class Row:
    height: int
    tint: tuple[int, int, int]
    member: bool
    current: bool


class Card:
    def __init__(self, height, *, won=None, corners=None):
        self.height = height
        self.power = corners is not None
        self.image = Image.new("RGB", _points(WIDTH, height), "#f4f6f9")
        self.draw = ImageDraw.Draw(self.image)
        self.fonts = {}
        self.is_member = member_lookup()
        # Render the soft header at low resolution so large teams don't cost extra memory.
        y, x = np.ogrid[0:565:4, 0:WIDTH:4]
        wash = np.full((len(y), x.size, 3), (244, 246, 249), dtype=np.float32)
        if corners is None:
            left = "#e0ecff" if won is None else ("#c7efe3" if won else "#fcdae0")
            corners = (ImageColor.getrgb(left), ImageColor.getrgb("#e5eeff"))
        center = (244, 246, 249) if self.power else ImageColor.getrgb("#e5efff")
        for cx, cy, rx, ry, color in (
            (60, -55, 770, 460, corners[0]),
            (760, -275, 780, 480, center),
            (1200, 30, 730, 452, corners[1]),
        ):
            alpha = np.clip(1 - ((x - cx) / rx) ** 2 - ((y - cy) / ry) ** 2, 0, 1) ** 2
            wash += alpha[..., None] * (color - wash)
        self.image.paste(Image.fromarray(np.uint8(wash.round())).resize(_points(WIDTH, 565)))

    def font(self, size, weight):
        key = size, weight
        if key not in self.fonts:
            self.fonts[key] = files.load_project_font(
                "resources/fonts/noto-sans-sc/NotoSansSC-VF.ttf", round(size * SCALE), weight)
        return self.fonts[key]

    def text(self, x, y, value, size, color=INK, weight=500, align="l", limit=None):
        label = " ".join(str(value).split())[:128]
        font = self.font(size, weight)
        if limit and font.getlength(label) > limit * SCALE:
            label = label[:max(1, int(2 * limit / size))]
            while label and font.getlength(label + "…") > limit * SCALE:
                label = label[:-1]
            label += "…"
        left, top, right, bottom = font.getbbox(label)
        offset = {"l": 0, "c": .5, "r": 1}[align] * (right - left)
        self.draw.text((round(x * SCALE - left - offset), round(y * SCALE - (top + bottom) / 2)),
                       label, fill=color, font=font)

    def box(self, x, y, width, height, color, radius=0):
        self.draw.rounded_rectangle(_points(x, y, x + width, y + height),
                                    round(radius * SCALE), fill=color)

    def dot(self, x, y, radius, color):
        self.draw.ellipse(_points(x - radius, y - radius, x + radius, y + radius), fill=color)

    def divider(self, y, color=LINE):
        self.draw.line(_points(60, y, WIDTH - 60, y), color, width=3)

    def circle_image(self, image, x, y, size):
        n = round(size * SCALE)
        mask = Image.new("L", (n, n))
        ImageDraw.Draw(mask).ellipse((0, 0, n - 1, n - 1), fill=255)
        thumb = ImageOps.fit(image, (n, n), method=Image.Resampling.LANCZOS)
        self.image.paste(thumb, _points(x - size / 2, y - size / 2), mask)

    def gauge(self, x, y, fraction, color, *, radius=49, stroke=6):
        """An open arc with round ends. The center is reserved for the primary value."""
        outer = radius + stroke / 2
        bounds = _points(x - outer, y - outer, x + outer, y + outer)
        for length, fill in ((1, "#dfe7ec"), (fraction, color)):
            if length <= 0:
                continue
            end = 132 + length * 276
            self.draw.arc(bounds, 132, end, fill=fill, width=stroke * SCALE)
            for angle in (132, end):
                self.dot(x + radius * cos(radians(angle)), y + radius * sin(radians(angle)),
                         stroke / 2, fill)

    def avatar(self, image, hero_name, x, y, size=84):
        if image is not None:
            self.circle_image(image, x, y, size)
        else:
            self.dot(x, y, size / 2, "#e4ebf4")
            name = str(hero_name or MISSING)
            middle = (len(name) + 1) // 2
            parts = (name,) if len(name) <= 3 else (name[:middle], name[middle:])
            text_size = min(21, (size - 14) // 3)
            for i, part in enumerate(parts):
                self.text(x, y + (i - (len(parts) - 1) / 2) * 23, part, text_size, TEXT, 550, "c", size - 14)

    def mvp(self, x, y, *, scale=1):
        self.box(x - 36 * scale, y - 15 * scale, 72 * scale, 30 * scale, "#fff1d9", 9 * scale)
        self.text(x, y, "MVP", 20 * scale, "#a4610c", 750, "c")

    def team(self, y, side, headings, rows, *, palette=None, label=None, heading_size=25):
        """Keep each row uniform in height, blending only at the seams."""
        height = CAP + (sum(row.height for row in rows) or ROW)
        width = WIDTH - 56
        mask = Image.new("L", _points(width, height))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1),
                                               30 * SCALE, fill=255)
        if rows:
            # Supersampling the gradients adds no detail. Only text and card edges need it.
            ys, xs = np.ogrid[0:height:4, 0:width:4]
            # Two identical stops per row keep the entire avatar area flat.
            # Crossfade only within 14 px of a row boundary, including the header.
            stops, tints = [CAP - 14], [(255, 255, 255)]
            top = CAP
            for row in rows:
                stops.extend((top + 14, top + row.height - 14))
                tints.extend([row.tint] * 2)
                top += row.height
            rgb = np.stack([np.interp(ys, stops, channel) for channel in zip(*tints)], axis=-1)
            fade = np.clip(1 - xs / (950 if self.power else 750), 0, 1)
            colors = 255 + fade[..., None] * (rgb - 255)
            base = Image.fromarray(np.uint8(colors.round())).resize(mask.size)
        else:
            base = "white"
        self.image.paste(base, _points(28, y), mask)
        top = y + CAP
        for row in rows:
            if row.member:
                self.box(41, top + ROW / 2 - 34, 4, 68, "#225bb2", 2)
            top += row.height
        cy = y + CAP / 2
        label_color, dot_color = palette or (TEAM[side], DOT[side])
        self.dot(69, cy, 8, dot_color)
        self.text(94, cy, label or ("我方", "对方")[side], 32, label_color, 670)
        for x, label in headings:
            self.text(x, cy, label, heading_size, GREY, 530, "c")
        if not headings:
            self.text(600, y + CAP + ROW / 2, "暂无玩家数据", 27, GREY, align="c")

    def metric(self, x, cy, column, value, label, palette, *, me=False, width=111, size=31, scale=1):
        shade, fill, weight = column.colors(value, palette)
        width, size = width * scale, size * scale
        if value is None:
            self.text(x, cy, MISSING, size, GREY, 450, "c")
            return
        self.text(x, cy - 14 * scale, label, size, shade, weight, "c", width + 22 * scale)
        left, top, height = x - width / 2, cy + 22 * scale, 8 * scale
        self.box(left, top, width, height, "#dfe8f2" if me else "#eaf0f5", height / 2)
        length = width * column.fraction(value)
        if length > 0:
            self.box(left, top, length, height, fill, min(height, length) / 2)

    def finish(self, gameseq):
        self.text(53, self.height - FOOT / 2, "笙煎守味", 22, GREY, 530)
        if gameseq is not None and str(gameseq).strip():
            self.text(1147, self.height - FOOT / 2, f"GameSeq {gameseq}", 22, GREY, 430, "r")
        return self.image.resize((WIDTH, self.height), Image.Resampling.LANCZOS)

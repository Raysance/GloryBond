"""Trusted chart library executed inside the sandbox; no IO or app imports."""

import re

import matplotlib as mpl
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, to_rgb
from matplotlib.image import BboxImage
from matplotlib.offsetbox import AnnotationBbox, OffsetImage
from matplotlib.patches import FancyBboxPatch, Polygon
from matplotlib.ticker import MaxNLocator
from matplotlib.transforms import Bbox, TransformedBbox
from PIL import Image


def apply_plot_style(theme):
    plt.rcParams.update(
        {
            "figure.facecolor": theme["background"],
            "axes.facecolor": "none",
            "text.color": theme["text"],
            "axes.labelcolor": theme["muted"],
            "xtick.color": theme["muted"],
            "ytick.color": theme["muted"],
            "axes.edgecolor": theme["grid"],
            "grid.color": theme["grid"],
            "axes.prop_cycle": mpl.cycler(color=theme["palette"]),
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.titleweight": "bold",
            "font.size": 11,
            "axes.titlepad": 14,
            "axes.labelpad": 10,
            "axes.titlesize": 16,
            "lines.linewidth": 2.4,
            "lines.solid_capstyle": "round",
            "axes.axisbelow": True,
            "axes.labelsize": 11,
            "legend.frameon": False,
            "savefig.facecolor": theme["background"],
            "axes.unicode_minus": False,
        }
    )


def _number(value, unit=""):
    value = float(value)
    text = f"{value:,.0f}" if value.is_integer() else f"{value:,.2f}".rstrip("0").rstrip(".")
    return text + unit


def _label(value):
    if isinstance(value, (int, float, np.number)) and not isinstance(value, bool):
        number = float(value)
        if np.isfinite(number) and number.is_integer():
            return str(int(number))
    return str(value)


def _numeric(frame, field):
    values = pd.to_numeric(frame[field], errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError(f"{field}包含缺失、非数值或非有限值，请先清理数据")
    return values


def _text_width(fig, text, size, weight="normal"):
    font = mpl.font_manager.FontProperties(size=size, weight=weight)
    pixels = fig.canvas.get_renderer().get_text_width_height_descent(text, font, False)[0]
    return pixels * 72 / fig.dpi


def _wrap(fig, text, width, size, weight="normal"):
    """Wrap at the available width in points, including unspaced Chinese."""
    lines = []
    for line in text.splitlines():
        while line:
            lo, hi = 1, len(line)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if _text_width(fig, line[:mid], size, weight) <= width:
                    lo = mid
                else:
                    hi = mid - 1
            lines.append(line[:lo].rstrip())
            line = line[lo:].lstrip()
    return lines


def _frost(colors, background, width, height):
    # Vary the header without touching the analysis RNG or series colors.
    rng = np.random.default_rng()
    y, x = np.ogrid[0:1:96j, 0:1:224j]
    wash = np.full((y.size, x.size, 3), to_rgb(background))
    # Offset the two soft pools of color independently. The fade meets the
    # flat canvas exactly, even when a wide pool sits low in the header.
    centers = rng.uniform(-0.06, 0.32), rng.uniform(0.68, 1.06)
    for cx, index in zip(centers, rng.permutation(len(colors))):
        cy = rng.uniform(-0.10, 0.15)
        rx, ry = rng.uniform(0.48, 0.90), rng.uniform(0.55, 0.88)
        tilt = rng.uniform(-0.32, 0.32)
        radius = ((x - cx - tilt * y) / rx) ** 2 + ((y - cy) / ry) ** 2
        blend = np.exp(-2.25 * radius) * (1 - y**4) ** 2
        wash += blend[..., None] * (to_rgb(colors[index]) - wash)
    size = (max(1, width * 3 // 4), max(1, height * 3 // 4))
    base = Image.fromarray(np.uint8(np.rint(wash * 255))).resize(size, Image.Resampling.BICUBIC)
    fade = np.linspace(1, 0, size[1], dtype=np.float32)[:, None]
    grain = rng.standard_normal(size[::-1], dtype=np.float32) * 0.8 * fade
    return np.rint(np.clip(np.asarray(base) + grain[..., None], 0, 255)).astype(np.uint8)


def _page(fig, theme, width, height):
    # Retain the whole page under bbox_inches="tight". A fixed-depth header
    # bounds the size of the texture even on 30-row charts.
    fig.add_artist(plt.Rectangle((0, 0), 1, 1, transform=fig.transFigure, fill=False, ec="none"))
    colors = theme.get("wash")
    if colors:
        pad = plt.rcParams["savefig.pad_inches"] * 72 + 1
        depth = min(height + pad, 270)
        bounds = Bbox.from_extents(-pad / width, 1 - depth / height, 1 + pad / width, 1 + pad / height)
        image = BboxImage(
            TransformedBbox(bounds, fig.transFigure),
            interpolation="bilinear",
            in_layout=False,
            clip_on=False,
            zorder=-2,
        )
        image.set_data(
            _frost(colors, theme["background"], int(fig.bbox.width), int(depth * fig.dpi / 72))
        )
        fig.add_artist(image)


def _canvas(params, theme, body):
    # Margins and row heights are in points. Grow the page for long headings
    # and captions, leaving the plot itself at the same size.
    width, margin = 720, 26
    available = width - 2 * margin
    fig = plt.figure(figsize=(width / 72, body / 72), dpi=180)
    title = _wrap(fig, params.get("title") or params["y"], available, 31, "bold")
    subtitle = _wrap(fig, params.get("subtitle", ""), available, 14)
    caption = _wrap(fig, params.get("caption", ""), available, 12)
    inline = (
        len(title) == len(subtitle) == 1
        and _text_width(fig, title[0], 31, "bold") + 34 + _text_width(fig, subtitle[0], 14) <= available
    )
    header = 82 + 40 * (len(title) - 1) + (0 if inline else 22 * len(subtitle))
    footer = 18 * len(caption) + 14 if caption else 0
    height = header + body + footer
    fig.set_figheight(height / 72)
    _page(fig, theme, width, height)
    left, right = margin / width, 1 - margin / width
    for i, line in enumerate(title):
        fig.text(left, 1 - (39 + 40 * i) / height, line, va="center", fontsize=31, weight="bold")
    for i, line in enumerate(subtitle):
        y = 44 if inline else header - 6 - 22 * (len(subtitle) - i)
        fig.text(
            right if inline else left,
            1 - y / height,
            line,
            va="center",
            ha="right" if inline else "left",
            fontsize=14,
            color=theme["muted"],
        )
    rule = 1 - header / height
    fig.add_artist(
        mpl.lines.Line2D(
            [left, right], [rule, rule], transform=fig.transFigure, color=theme["grid"], lw=0.7
        )
    )
    for i, line in enumerate(caption):
        fig.text(
            left, (footer - 10 - i * 18) / height, line, va="center", fontsize=12, color=theme["muted"]
        )
    if params["kind"] == "bar":
        bottom, top = footer + 12, height - header - 12
    else:
        bottom, top = footer + 64, height - header - 24
    ax = fig.add_axes([0.14, bottom / height, right - 0.14, (top - bottom) / height])
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, pad=9)
    if params["kind"] != "bar":
        ax.grid(axis="y", color=theme["text"], alpha=0.12, linewidth=0.7)
    return fig, ax


def _portrait(ax, image, xy, coords, size, offset=(0, 0)):
    icon = OffsetImage(image, zoom=size / image.shape[0], interpolation="lanczos")
    ax.add_artist(
        AnnotationBbox(
            icon,
            xy,
            xycoords=coords,
            xybox=offset,
            boxcoords="offset points",
            frameon=False,
            pad=0,
            annotation_clip=False,
            zorder=7,
        )
    )


def _portrait_ticks(ax, texts, icons, size, *, vertical=False):
    # Keep the original label's extent for layout, including mixed text/icons.
    if size < 13:
        return
    for text in texts:
        icon = icons.get(text.get_text())
        if icon is not None:
            text.set_alpha(0)
            if vertical:
                _portrait(ax, icon, (1, 0.5), text, size, (-size / 2, 0))
            else:
                _portrait(ax, icon, (0.5, 0.5), text, size)


def _legend(ax, count, icons):
    fig = ax.figure
    legend = ax.legend(
        loc="lower right",
        bbox_to_anchor=(1, 1),
        borderaxespad=0,
        borderpad=0.7,
        ncol=min(4, count),
        columnspacing=1.6,
        handlelength=1.7,
        fontsize=11,
    )
    for handle in legend.legend_handles:
        if isinstance(handle, mpl.collections.PathCollection):
            handle.set_sizes([100])
    bounds = legend.get_window_extent().transformed(fig.transFigure.inverted())
    box = ax.get_position()
    # Use the free end of a short heading, otherwise reserve a separate row.
    header = [t.get_window_extent().x1 for t in fig.texts if t.get_position()[1] > box.y1]
    if bounds.height < 0.11 and max(header, default=0) < (bounds.x0 - 0.02) * fig.bbox.width:
        legend.set_bbox_to_anchor((box.x1, (1 + box.y1 - bounds.height) / 2), transform=fig.transFigure)
    else:
        ax.set_position([box.x0, box.y0, box.width, box.height - bounds.height])
    _portrait_ticks(ax, legend.get_texts(), icons, 19)


def _bar(frame, p, theme, ax, rows_per_column):
    values = _numeric(frame, p["y"])
    unit = p.get("unit", "")
    icons = p["portraits"].get(p["x"], {})
    labels = [_number(v, unit) for v in values]
    annotate = p.get("annotate", True)
    tracks = annotate and values.min() >= 0
    split = len(frame) > rows_per_column
    box = ax.get_position()
    fig = ax.figure
    width, height_pt = fig.get_size_inches() * 72
    margin = 1 - box.x1
    gap = 44 / width if split else 0
    column_width = (1 - 2 * margin - gap) / (2 if split else 1)
    name_size = 12 if split else 13
    names = ["\n".join(_wrap(fig, str(v), 110 if split else 145, name_size)) for v in frame[p["x"]]]
    # Measure both columns together: identical values must occupy identical
    # lengths, including when only one column contains a text fallback.
    name_width = max(
        (
            _text_width(fig, line, name_size)
            for name in names
            if name not in icons
            for line in name.splitlines()
        ),
        default=0,
    )
    if split:
        indent = max(44, name_width + 12) / width
    else:
        indent = max(box.x0, name_width / width + 0.09) - margin
    bottom, top = box.y0, box.y1
    reserve = 0
    headings = tracks and (p.get("x_label") or p.get("y_label"))
    if tracks:
        label_size = 15 if split else 20
        number_width = max(_text_width(fig, label, label_size, "bold") for label in labels)
        scale = min(1, (86 if split else 200) / number_width)
        label_size *= scale
        reserve = max(50 if split else 102, number_width * scale + (12 if split else 24)) / width
        maximum = 100 if unit.strip() in ("%", "％") and values.max() <= 100 else values.max() or 1
        if headings:
            top -= 23 / height_pt
    else:
        bottom += 52 / height_pt
        lo, hi = min(0.0, values.min()), max(0.0, values.max())
        pad = (hi - lo or 1) * (0.18 if annotate else 0.04)

    axes = [ax]
    if split:
        axes.append(fig.add_axes(box.bounds))
        fig.add_artist(
            mpl.lines.Line2D(
                [0.5, 0.5], [box.y0, box.y1], transform=fig.transFigure, color=theme["grid"], lw=0.7
            )
        )
    for column, chart in enumerate(axes):
        start = column * rows_per_column
        left = margin + column * (column_width + gap)
        chart.set_position([left + indent, bottom, column_width - indent - reserve, top - bottom])
        chart.set_ylim(rows_per_column - 0.5, -0.5)
        if tracks:
            chart.set_xlim(0, maximum)
            chart.set_axis_off()
            if headings:
                for x, label, align in [
                    (left, p.get("x_label") or p["x"], "left"),
                    (left + column_width, p.get("y_label") or p["y"], "right"),
                ]:
                    fig.text(
                        x,
                        box.y1 - 8 / height_pt,
                        label,
                        va="center",
                        ha=align,
                        color=theme["muted"],
                        fontsize=12,
                    )
        else:
            ticks = names[start : start + rows_per_column]
            chart.set_yticks(range(len(ticks)), ticks, fontsize=name_size, color=theme["text"])
            chart.spines[:].set_visible(False)
            chart.tick_params(length=0, pad=9)
            chart.grid(axis="x", color=theme["text"], alpha=0.12, linewidth=0.7)
            _portrait_ticks(chart, chart.get_yticklabels(), icons, 24, vertical=True)
            chart.tick_params(axis="y", pad=10 if split else 14)
            chart.xaxis.set_major_locator(MaxNLocator(nbins=4 if split else 6))
            chart.set_xlim(lo - (pad if lo < 0 else 0), hi + (pad if values.max() >= 0 else 0))
            chart.axvline(0, color=theme["muted"], linewidth=0.8, alpha=0.5)
            chart.set_xlabel(p.get("y_label") or p["y"])
    primary = theme["palette"][0]
    maximum_value = values.max()
    xs, ys = np.abs(ax.transData.get_matrix().diagonal()[:2])
    height = min(0.34, 6 * fig.dpi / 72 / ys)

    def pill(chart, row, value, color):
        radius = min(abs(value) / 2, height / 2 * ys / xs)
        chart.add_patch(
            FancyBboxPatch(
                (min(0, value), row - height / 2),
                abs(value),
                height,
                boxstyle=f"round,pad=0,rounding_size={radius}",
                mutation_aspect=xs / ys,
                facecolor=color,
                edgecolor="none",
                zorder=3,
            )
        )

    for i, value in enumerate(values):
        column, row = divmod(i, rows_per_column)
        chart = axes[column]
        highlight = value == maximum_value
        ink = theme.get("bar_ink", primary) if highlight else theme["text"]
        if tracks:
            left = margin + column * (column_width + gap)
            y = top - (row + 0.5) * (top - bottom) / rows_per_column
            if names[i] in icons:
                diameter = min(42, 0.8 * ys * 72 / fig.dpi)
                center = left + (15 if split else 23) / width
                _portrait(chart, icons[names[i]], (center, y), fig.transFigure, diameter)
            else:
                fig.text(left, y, names[i], va="center", fontsize=name_size)
            fig.text(
                left + column_width,
                y,
                labels[i],
                va="center",
                ha="right",
                fontsize=label_size,
                weight="bold" if highlight else "normal",
                color=ink,
            )
            pill(chart, row, maximum, theme.get("track", theme["grid"]))
        elif annotate:
            chart.annotate(
                labels[i],
                (value, row),
                xytext=(9 if value >= 0 else -9, 0),
                textcoords="offset points",
                ha="left" if value >= 0 else "right",
                va="center",
                fontsize=12,
                weight="bold",
                color=ink,
            )
        if value:
            color = theme.get("bar_highlight", primary) if highlight else theme.get("bar", primary)
            pill(chart, row, value, color)


def _line(frame, p, theme, ax):
    _numeric(frame, p["y"])
    series = (
        [(str(key), part.copy()) for key, part in frame.groupby(p["group"], sort=False, dropna=False)]
        if p.get("group")
        else [("", frame.copy())]
    )
    if len(series) > 8:
        raise ValueError("折线图最多8个系列，请先筛选")
    dates = frame[p["x"]].map(lambda v: bool(re.match(r"^\d{4}-\d{2}-\d{2}", str(v)))).all()
    numeric_x = pd.api.types.is_numeric_dtype(frame[p["x"]])
    categories = list(dict.fromkeys(str(v) for v in frame[p["x"]]))
    all_x, all_y, labels = [], [], []
    for index, (name, part) in enumerate(series):
        if part[p["x"]].duplicated().any():
            raise ValueError("同一折线系列包含重复x，请先在SQL明确聚合")
        if dates:
            part = part.assign(_date=pd.to_datetime(part[p["x"]], errors="raise")).sort_values("_date")
            x = mdates.date2num(part["_date"].to_numpy())
        elif numeric_x:
            part = part.sort_values(p["x"])
            x = _numeric(part, p["x"])
        else:
            x = np.array([categories.index(str(v)) for v in part[p["x"]]])
        y = _numeric(part, p["y"])
        all_x.extend(x)
        all_y.extend(y)
        color = theme["palette"][index % len(theme["palette"])]
        ax.plot(
            x,
            y,
            color=color,
            linewidth=2.6,
            linestyle="-" if index < len(theme["palette"]) else "--",
            marker="o" if len(x) <= 48 else None,
            markersize=6,
            markeredgecolor=theme["card"],
            markeredgewidth=1,
            label=name or p["y"],
            zorder=3,
        )
        if len(series) == 1 and len(x) > 1 and np.ptp(x) > 0:
            lower = float(y.min()) - max(float(np.ptp(y)) * 0.25, abs(float(y.mean())) * 0.03, 1e-6)
            upper = float(y.max())
            if upper > lower:
                rgba = np.zeros((256, 1, 4))
                rgba[:, :, :3] = to_rgb(color)
                rgba[:, :, 3] = np.linspace(0, 0.22, 256)[:, None]
                image = ax.imshow(
                    rgba,
                    extent=[x.min(), x.max(), lower, upper],
                    aspect="auto",
                    origin="lower",
                    zorder=1,
                )
                polygon = Polygon(
                    np.vstack([[x[0], lower], np.column_stack([x, y]), [x[-1], lower]]),
                    closed=True,
                    transform=ax.transData,
                )
                image.set_clip_path(polygon)
        if p.get("annotate", True):
            points = {len(y) - 1}
            if len(series) == 1:
                points.add(int(np.argmax(y)))
            for i in sorted(points):
                ax.scatter(
                    [x[i]],
                    [y[i]],
                    s=90,
                    color=color,
                    edgecolor=theme["card"],
                    linewidth=2,
                    zorder=4,
                )
                labels.append((x[i], y[i], color, i == len(y) - 1))
    if dates:
        if all(t.is_integer() for t in all_x):
            start, end = min(all_x), max(all_x)
            ticks = np.linspace(start, end, min(7, int(end - start) + 1)).round()
            year = mdates.num2date(start).year
            fmt = "%m/%d" if year == mdates.num2date(end).year else "%Y/%m/%d"
            tick_labels = [mdates.num2date(t).strftime(fmt) for t in ticks]
            if fmt == "%m/%d" and str(year) not in p.get("title", "") + p.get("subtitle", ""):
                tick_labels[0] = f"{year}/{tick_labels[0]}"
            ax.set_xticks(ticks, tick_labels)
        else:
            locator = mdates.AutoDateLocator(minticks=4, maxticks=7)
            ax.xaxis.set_major_locator(locator)
            ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
    elif not numeric_x:
        ticks = np.unique(np.linspace(0, len(categories) - 1, min(8, len(categories)), dtype=int))
        ax.set_xticks(ticks, [categories[i] for i in ticks])
    x_min, x_max = min(all_x), max(all_x)
    y_min, y_max = min(all_y), max(all_y)
    x_pad = (x_max - x_min) * 0.045 or 0.5
    y_pad = max((y_max - y_min) * 0.17, abs(float(np.mean(all_y))) * 0.03, 1e-6)
    ax.set_xlim(x_min - x_pad, x_max + x_pad * (3 if labels and x_max != x_min else 1))
    ax.set_ylim(y_min - y_pad, y_max + 1.5 * y_pad)
    if len(series) > 1:
        _legend(ax, len(series), p["portraits"].get(p["group"], {}))
    if not numeric_x and not dates:
        _portrait_ticks(ax, ax.get_xticklabels(), p["portraits"].get(p["x"], {}), 24)
    # Space nearby endpoints in display coordinates without moving any data.
    labels.sort(key=lambda item: item[1])
    height = ax.bbox.height * 72 / ax.figure.dpi
    low, high = ax.get_ylim()
    anchors = [(item[1] - low) * height / (high - low) for item in labels]
    positions = anchors.copy()
    for i in range(1, len(positions)):
        positions[i] = max(positions[i], positions[i - 1] + 18)
    for i in reversed(range(len(positions))):
        ceiling = positions[i + 1] - 18 if i + 1 < len(positions) else height - 8
        positions[i] = min(positions[i], ceiling)
    for (x, y, color, last), start, end in zip(labels, anchors, positions):
        shift = end - start if len(series) > 1 else 0
        ax.annotate(
            _number(y, p.get("unit", "")),
            (x, y),
            xytext=(13, shift) if last else (0, 12),
            textcoords="offset points",
            ha="left" if last else "center",
            va="center" if last else "bottom",
            fontsize=12,
            color=color,
            weight="bold",
            zorder=5,
            arrowprops={"arrowstyle": "-", "color": color, "lw": 1, "shrinkB": 5, "relpos": (0, 0.5)}
            if shift
            else None,
        )
    ax.set_xlabel(p.get("x_label") or p["x"])
    ax.set_ylabel(p.get("y_label") or p["y"])


def _scatter(frame, p, theme, ax):
    x, y = _numeric(frame, p["x"]), _numeric(frame, p["y"])
    sizes = np.full(len(frame), 125.0)
    ax.grid(axis="x", color=theme["text"], alpha=0.12, linewidth=0.7)
    if p.get("value"):
        weights = _numeric(frame, p["value"])
        if (weights < 0).any():
            raise ValueError("气泡面积不能使用负值")
        sizes = 65 + 460 * weights / max(float(weights.max()), 1.0)
    if p.get("group"):
        groups = list(dict.fromkeys(str(v) for v in frame[p["group"]]))
        if len(groups) > 12:
            raise ValueError("散点分组最多12类")
        for i, key in enumerate(groups):
            mask = frame[p["group"]].astype(str).to_numpy() == key
            ax.scatter(
                x[mask],
                y[mask],
                s=sizes[mask],
                color=theme["palette"][i % len(theme["palette"])],
                label=key,
                marker="o" if i < len(theme["palette"]) else "D",
                alpha=0.85,
                edgecolor=theme["card"],
                linewidth=1.8,
                zorder=3,
            )
        _legend(ax, len(groups), p["portraits"].get(p["group"], {}))
    else:
        cmap = LinearSegmentedColormap.from_list("scatter", [theme["palette"][0], theme["accent"]])
        ax.scatter(
            x,
            y,
            s=sizes,
            c=y,
            cmap=cmap,
            alpha=0.85,
            edgecolor=theme["card"],
            linewidth=1.8,
            zorder=3,
        )
    if p.get("annotate", True) and p.get("label"):
        icons = p["portraits"].get(p["label"], {})
        for i in np.argsort(y)[-min(5, len(y)) :]:
            name = str(frame.iloc[i][p["label"]])
            if name in icons:
                _portrait(ax, icons[name], (x[i], y[i]), "data", 23, (0, sizes[i] ** 0.5 / 2 + 14))
                continue
            ax.annotate(
                name,
                (x[i], y[i]),
                xytext=(0, sizes[i] ** 0.5 / 2 + 4),
                ha="center",
                va="bottom",
                zorder=4,
                textcoords="offset points",
                fontsize=10,
                color=theme["text"],
            )
    ax.margins(x=0.10, y=0.20)
    ax.set_xlabel(p.get("x_label") or p["x"])
    ax.set_ylabel(p.get("y_label") or p["y"])


def _heatmap(frame, p, theme, ax, fig):
    if p.get("value"):
        frame = frame.assign(**{p["value"]: _numeric(frame, p["value"])})
        if frame.duplicated([p["x"], p["y"]]).any() and not p.get("aggregation"):
            raise ValueError("热力图格子存在重复值，请先聚合或显式指定aggregation")
        matrix = (
            frame.pivot_table(
                index=p["y"],
                columns=p["x"],
                values=p["value"],
                aggfunc=p["aggregation"],
            )
            if p.get("aggregation")
            else frame.pivot(index=p["y"], columns=p["x"], values=p["value"])
        )
        # Preserve the query's order for text categories (e.g. weekday names).
        for axis, key in enumerate(("y", "x")):
            field = frame[p[key]]
            if pd.api.types.is_string_dtype(field):
                order = pd.Index(field.dropna().unique())
                matrix = matrix.reindex(order.intersection(matrix.axes[axis], sort=False), axis=axis)
    else:
        matrix = frame.select_dtypes(include="number").drop(columns=[p["x"]], errors="ignore").copy()
        matrix.index = frame[p["x"]].astype(str)
        if matrix.empty:
            raise ValueError("宽表热力图没有数值列")
        if p["y"] not in matrix.columns:
            raise ValueError("宽表热力图的y必须是数值列")
        if matrix.index.duplicated().any():
            raise ValueError("宽表行标签重复，请明确区分或先聚合")
    if p.get("fill_value") is not None:
        matrix = matrix.fillna(p["fill_value"])
    if max(matrix.shape) > 40:
        raise ValueError("热力图最多40行/列，请明确筛选")
    values = matrix.to_numpy(dtype=float)
    if np.isinf(values).any():
        raise ValueError("热力图不能包含无穷值")
    if not np.isfinite(values).any():
        raise ValueError("热力图没有有效值")
    cmap = LinearSegmentedColormap.from_list("heatmap", theme["heatmap"]).with_extremes(
        bad=theme["card"]
    )
    image = ax.imshow(np.ma.masked_invalid(values), cmap=cmap, aspect="auto", interpolation="nearest")
    ax.grid(False)
    ax.spines[:].set_visible(False)
    box = ax.get_position()
    ax.set_position([box.x0, box.y0, box.width - 0.05, box.height])
    columns = [_label(c) for c in matrix.columns]
    rows = [_label(c) for c in matrix.index]
    rotate = len(columns) * max(map(len, columns)) > 64
    ax.set_xticks(
        range(len(columns)),
        columns,
        rotation=90 if rotate else 0,
        fontsize=10 if len(columns) <= 20 else 8,
    )
    ax.set_yticks(range(len(rows)), rows, fontsize=11 if len(rows) <= 20 else 8)
    row_field = p["y"] if p.get("value") else p["x"]
    _portrait_ticks(
        ax,
        ax.get_yticklabels(),
        p["portraits"].get(row_field, {}),
        min(23, 240 / len(rows)),
        vertical=True,
    )
    if p.get("value"):
        _portrait_ticks(
            ax, ax.get_xticklabels(), p["portraits"].get(p["x"], {}), min(23, 440 / len(columns))
        )
    ax.set_xticks(np.arange(0.5, len(columns) - 0.5), minor=True)
    ax.set_yticks(np.arange(0.5, len(rows) - 0.5), minor=True)
    ax.grid(
        which="minor", color=theme["card"], alpha=0.8, linewidth=0.8 if max(values.shape) > 20 else 1.6
    )
    ax.tick_params(which="minor", length=0)
    if p.get("annotate", True) and values.size <= 120:
        for row, col in np.ndindex(values.shape):
            if not np.isfinite(values[row, col]):
                continue
            rgb = cmap(image.norm(values[row, col]))[:3]
            ink = "#FFFFFF" if np.dot(rgb, [0.2126, 0.7152, 0.0722]) < 0.52 else "#26314B"
            ax.text(
                col,
                row,
                _number(values[row, col]),
                ha="center",
                va="center",
                fontsize=11 if max(values.shape) <= 12 else 8,
                weight="bold",
                color=ink,
            )
    colorbar = fig.colorbar(image, ax=ax, fraction=0.024, pad=0.038, aspect=35)
    colorbar.outline.set_visible(False)
    colorbar.ax.tick_params(length=0, labelsize=9, pad=6)
    colorbar.locator = MaxNLocator(nbins=5)
    colorbar.update_ticks()
    colorbar.set_label(p.get("unit") or p.get("value") or p["y"], fontsize=10, color=theme["muted"])
    ax.set_xlabel(p.get("x_label") or p["x"])
    ax.set_ylabel(p.get("y_label") or (p["y"] if p.get("value") else p["x"]))
    return {
        "matrix_rows": len(matrix.index),
        "matrix_columns": len(matrix.columns),
        "missing_cells": int(np.isnan(values).sum()),
    }


def _donut(frame, p, theme, ax):
    values = _numeric(frame, p["y"])
    if len(frame) > 10 or (values < 0).any() or values.sum() <= 0:
        raise ValueError("环形图需1–10类非负数值且合计大于零")
    labels = frame[p["x"]].astype(str).tolist()
    icons = p["portraits"].get(p["x"], {})
    fig = ax.figure
    box = ax.get_position()
    height = fig.get_figheight() * 72
    bottom = box.y0 - 30 / height
    span = box.height + 36 / height
    ax.set_position([0.055, bottom, 0.41, span])
    wedges, _ = ax.pie(
        values,
        colors=theme["palette"],
        startangle=90,
        counterclock=False,
        radius=1.17,
        wedgeprops={"width": 0.34, "edgecolor": theme["card"], "linewidth": 1.4},
    )
    total = values.sum()
    number = _number(total, p.get("unit", ""))
    ax.text(
        0, 0.06, number, ha="center", va="center", fontsize=min(27, 160 / len(number)), weight="bold"
    )
    ax.text(0, -0.21, "合计", ha="center", va="center", fontsize=11, color=theme["muted"])

    # Keep small slices readable by aligning every share alongside its raw value.
    table = fig.add_axes([0.51, bottom, 0.425, span], xlim=(0, 1), ylim=(0, 1))
    table.set_axis_off()
    step = min(43 / (height * span), 1 / (len(labels) + 1))
    top = 0.5 + step * len(labels) / 2
    for x, heading in [(0, p.get("x_label") or p["x"]), (0.68, p.get("y_label") or p["y"]), (1, "占比")]:
        table.text(
            x, top, heading, va="center", ha="right" if x else "left", fontsize=10, color=theme["muted"]
        )
    for i, (wedge, label, value) in enumerate(zip(wedges, labels, values), 1):
        y = top - step * i
        table.axhline(y + step / 2, lw=0.7, color=theme["text"], alpha=0.12)
        table.plot(0.02, y, "o", ms=9, color=wedge.get_facecolor())
        if label in icons:
            _portrait(table, icons[label], (0.13, y), "data", min(29, step * height * span * 0.82))
        else:
            table.text(0.07, y, label, va="center", fontsize=12)
        table.text(0.68, y, _number(value), va="center", ha="right", fontsize=12)
        table.text(1, y, f"{value / total:.1%}", va="center", ha="right", fontsize=12, weight="bold")


def render_chart(frame, params, theme, *, portraits=None):
    params = {**params, "portraits": portraits or {}}
    frame = pd.DataFrame(frame).copy()
    if frame.empty:
        raise ValueError("没有可绘制的数据")
    required = {
        params["x"],
        params["y"],
        *[params[k] for k in ("group", "label", "value") if params.get(k)],
    }
    if required - set(frame.columns):
        raise ValueError("绘图字段不存在")
    kind = params["kind"]
    heights = {"heatmap": 405, "line": 352, "scatter": 352, "donut": 352}
    if kind == "bar":
        if len(frame) > 200:
            raise ValueError("条形图最多200条，请在查询中明确筛选")
        rows_per_column = len(frame) if len(frame) <= 30 else (len(frame) + 1) // 2
        # Allow room for wrapped headings under the 16 MP delivery limit.
        if rows_per_column == len(frame):
            heights["bar"] = min(996, max(134, 24 + 55 * len(frame)))
        else:
            heights["bar"] = min(2700, 47 + 36 * rows_per_column)
    if kind not in heights:
        raise ValueError("未知图表类型")
    with plt.rc_context():
        apply_plot_style(theme)
        fig, ax = _canvas(params, theme, heights[kind])
        try:
            extra = {}
            if kind == "bar":
                _bar(frame, params, theme, ax, rows_per_column)
            elif kind == "line":
                _line(frame, params, theme, ax)
            elif kind == "scatter":
                _scatter(frame, params, theme, ax)
            elif kind == "heatmap":
                extra = _heatmap(frame, params, theme, ax, fig)
            else:
                _donut(frame, params, theme, ax)
            if kind in {"line", "scatter"}:
                ax.yaxis.set_major_locator(MaxNLocator(nbins=6))
        except Exception:
            plt.close(fig)
            raise
    return {"kind": kind, "theme": theme["name"], "rows": len(frame), **extra}

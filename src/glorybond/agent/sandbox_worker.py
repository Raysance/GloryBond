"""Runs inside the isolated filesystem/network namespace, without app imports."""

import base64
import json
import sys
from functools import partial
from pathlib import Path

# Append instead of PYTHONPATH: server packages must not shadow stdlib modules.
sys.path.append("/opt/site-packages")

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def card_fonts(source, text, directory):
    """Matplotlib reads the thin default of this variable font. Pin two
    weights for the glyphs used by this request in the sandbox's tmpfs."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    with TTFont(source) as font:
        glyphs = subset.Subsetter()
        glyphs.populate(unicodes=set(range(32, 127)) | set(map(ord, text)))
        glyphs.subset(font)
        paths = []
        for weight in (400, 700):
            face = instantiateVariableFont(font, {"wght": weight}, updateFontNames=True)
            path = directory / f"NotoSansSC-{weight}.ttf"
            face.save(path)
            paths.append(str(path))
        return paths


def decode_portraits(portraits):
    images = {}
    if portraits:
        y, x = np.ogrid[-47.5:48, -47.5:48]
        alpha = (255 * np.clip(48 - np.hypot(x, y), 0, 1)).astype(np.uint8)
        for name, encoded in portraits.items():
            rgb = np.frombuffer(base64.b64decode(encoded), dtype=np.uint8).reshape(96, 96, 3)
            images[name] = np.dstack([rgb, alpha])
    return images


def main():
    raw = sys.stdin.read()
    payload = json.loads(raw)
    paths = payload.get("font_paths", [])
    source = Path("/opt/NotoSansSC-VF.ttf")
    if source.is_file():
        paths = card_fonts(source, raw, Path("/tmp")) + paths
    fonts = []
    for path in paths:
        fm.fontManager.addfont(path)
        family = fm.FontProperties(fname=path).get_name()
        if family not in fonts:
            fonts.append(family)
    plt.rcParams.update(
        {
            "font.family": fonts + ["DejaVu Sans"],
            "font.sans-serif": fonts + ["DejaVu Sans"],
            "axes.unicode_minus": False,
            "axes.spines.top": False,
            "axes.spines.right": False,
        }
    )
    datasets = payload.get("data", {})
    namespace = {
        "pd": pd,
        "np": np,
        "plt": plt,
        "df": pd.DataFrame(next(iter(datasets.values()), [])),
        "datasets": datasets,
        "plot_themes": payload["plot_catalog"]["themes"],
    }
    exec(compile(payload["plot_renderer"], "<trusted_plot_renderer>", "exec"), namespace)
    if payload.get("hero_portraits"):
        portraits = decode_portraits(payload["hero_portraits"])
        namespace["render_chart"] = partial(
            namespace["render_chart"], portraits={key: portraits for key in payload["hero_columns"]}
        )
    namespace["apply_plot_style"](
        payload["plot_catalog"]["themes"][payload["plot_catalog"]["default_theme"]]
    )
    exec(compile(payload["code"], "<generated>", "exec"), namespace)
    if plt.get_fignums():
        plt.savefig(
            "/work/plot.png",
            dpi=180,
            bbox_inches="tight",
            facecolor=plt.gcf().get_facecolor(),
        )
    with open("/work/result.json", "w") as file:
        json.dump(namespace.get("result"), file, default=str, ensure_ascii=False)


if __name__ == "__main__":
    main()

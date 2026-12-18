"""Build private online and standalone copies using a separate local media directory."""

import argparse
import base64
import hashlib
import html
import io
import json
import os
import re
from pathlib import Path

import qrcode
from fontTools import subset
from fontTools.ttLib import TTFont

from glorybond.storage import annual_reports as reports

PROJECT = Path(__file__).resolve().parents[2]
TEMPLATES = PROJECT / "src/glorybond/apps/web/templates/CommonPages/AnnualReport"
FONT = PROJECT / "resources/fonts/noto-sans-sc"
SCRIPTS = (
    "scene",
    "canyon",
    "visuals",
    "artwork",
    "team",
    "print",
    "quiz",
    "motion",
    "matches",
    "gestures",
    "main",
    "sound",
    "list",
    "ask",
)


def encoded(buf):
    return base64.b64encode(buf).decode("ascii")


def data_image(path):
    buf = path.read_bytes()
    mime = (
        "jpeg"
        if buf.startswith(b"\xff\xd8")
        else "webp"
        if buf.startswith(b"RIFF")
        else "png"
    )
    return f"data:image/{mime};base64," + encoded(buf)


def packed(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )


def external(folder, raw, suffix):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = hashlib.sha256(raw).hexdigest() + "." + suffix
    path = folder / name
    if not path.exists():
        path.write_bytes(raw)
    elif path.read_bytes() != raw:
        raise ValueError("资源摘要异常")
    return "assets/" + name


def assets(data, source, folder_out=None):
    parts = data["sections"]
    heroes = parts[1]["rows"]
    regular = parts[3]["rows"][:5]
    if (
        not heroes
        or len(heroes) != data["summary"]["heroes"]
        or len({r["icon"] for r in heroes}) != len(heroes)
    ):
        raise ValueError("英雄清单与已出场数不一致")
    if any(
        sum(r[k] for r in heroes) != data["summary"][k]
        for k in ("n", "w", "mvp", "seconds", "k", "d", "a")
    ):
        raise ValueError("英雄明细与年度汇总不一致")
    if (
        parts[3]["n"] != data["summary"]["mates"]
        or sum(m[0] for m in parts[0]["months"]) != data["summary"]["n"]
    ):
        raise ValueError("月度或同队汇总不一致")
    manifest = json.loads((source / "posters/index.json").read_text())
    art = {h["icon"]: h["name"] for h in heroes}
    for p in regular:
        art[p["icon"]] = p["hero"]
    if parts[8]["rows"]:
        first = parts[8]["rows"][0]["first"]
        art[first["partner"]] = first["other"]
    for pair in parts[9]["rows"]:
        art[pair["partner"]] = pair["other"]
    needed = set(art) | {p["icon"] for g in parts[10]["games"] for p in g["picks"]}
    needed.update(
        g[k]
        for r in parts[8]["rows"]
        for g in (r["first"], r["last"])
        for k in ("icon", "partner")
    )
    for b in parts[3]["rows"]:
        needed.add(b["icon"])
        for item in ("pair", "latest"):
            if item in b:
                needed.update((b[item]["icon"], b[item]["partner"]))
    figs = {p.stem: p for p in (source / "medals").glob("*.img")}
    figs.update({p.stem: p for p in (source / "medals").glob("*.webp")})
    files = {k: data_image(figs[k]) for k in sorted(needed) if k in figs}
    missing = needed - set(files)
    if missing:
        print("缺少头像，使用英雄名", sorted(missing))
    for k, name in art.items():
        if not k.isdecimal():
            raise ValueError("英雄编号无效")
        entry = manifest.get(k)
        if not entry:
            raise ValueError("缺少原皮海报 " + k)
        picture = source / f"posters/p{k}.webp"
        if (
            not entry.get("base")
            or entry["name"] != name
            or not (
                entry["source"].endswith(f"/{k}/{k}-bigskin-1.jpg")
                or entry["source"]
                == "https://game-1255653016.file.myqcloud.com/manage/compress/custom_wzry_A1/"
                + {
                    "138": "3f2ecfa22ae337321d3236e98fc874b1",
                    "188": "97300852fdc20771e547acf17fe5a925",
                    "547": "25e7c82c46273bc9406eb73401ae76a4",
                    "646": "ffab130dd394777445299c817dc3ebf7",
                }.get(k, "!")
                + ".jpg"
            )
            or hashlib.sha256(picture.read_bytes()).hexdigest() != entry["sha256"]
        ):
            raise ValueError(f"海报校验失败 {k}")
        files["p" + k] = data_image(picture)
    print(
        "原皮海报",
        sum("p" + k in files for k in art),
        "无海报时使用头像",
        len(art.keys() - manifest.keys()),
    )
    skip = {
        "trophy",
        "heroBadge",
        "achieve",
        "uiChamp",
        "pass",
        "seal",
        "spin",
        "jewel",
        "badge",
        "arc",
        "ticks",
        "teamBase",
        "menuBar",
        "confirm",
        "smallShard",
        "bubble",
        "navShare",
    }
    for folder in ("frames", "map", "ui", "sky", "units"):
        files.update(
            {
                p.stem: data_image(p)
                for p in sorted((source / folder).glob("*.webp"))
                if p.stem not in skip
            }
        )
    if folder_out:
        for key, uri in files.items():
            prefix, payload = uri.split(",", 1)
            typ = prefix[11:].split(";")[0]
            if typ not in ("webp", "png", "jpeg"):
                raise ValueError(typ)
            files[key] = external(folder_out, base64.b64decode(payload), typ)
    return files


def share_info(url):
    if not url:
        return None
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    code.add_data(url)
    return {
        "url": url,
        "matrix": [
            "".join("1" if cell else "0" for cell in row) for row in code.get_matrix()
        ],
    }


def list_avatars(data, source, folder, files):
    """Only the report owner's hero thumbnails are shown in the match list."""
    book = data.get("battles")
    if not book:
        return {}
    games = book["games"]
    if (
        len(games) != data["summary"]["n"]
        or sum(g[3] for g in games) != data["summary"]["w"]
        or len({g[0] for g in games}) != len(games)
        or not set(book["mate"]) <= {m["name"] for m in data["sections"][3]["rows"]}
    ):
        raise ValueError("对局明细与年报的场次、开局时间或搭档不一致")

    def add(key, path):
        if key not in files:
            files[key] = (
                external(folder, path.read_bytes(), path.suffix[1:])
                if folder
                else data_image(path)
            )
        return key

    used = {book["hero"][game[4]] for game in games}
    heroes = json.loads((source / "posters/index.json").read_text())
    avatars = {}
    for key, hero in heroes.items():
        path = source / "medals" / f"{key}.webp"
        if hero["name"] in used and key.isdecimal() and path.is_file():
            avatars[hero["name"]] = (
                key if key in files else add("extraHero" + key, path)
            )
    return avatars


def hero_voice(data, source):
    """Use one verified recording and its own caption for the most played hero."""
    folder = source / "sound/voice"
    index = folder / "index.json"
    if not index.is_file():
        return None
    hero = data["sections"][1]["rows"][0]
    key = str(hero["icon"])
    if not re.fullmatch(r"[0-9]+", key):
        raise ValueError("英雄编号无效")
    entry = json.loads(index.read_bytes()).get(key)
    if entry is None:
        return None
    line = entry["line"]
    if (
        entry["hero"] != hero["name"]
        or not isinstance(line, str)
        or not line.strip()
        or len(line) > 100
    ):
        raise ValueError("请核对本命英雄与语音台词")
    raw = (folder / f"{key}.mp3").read_bytes()
    if not raw or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise ValueError("请核对英雄语音与素材清单")
    return {"hero": hero["name"], "line": line}, raw


def render(data, source, shared=None, *, share="", game_names=None):
    page, _ = _render_with_quote(data, source, shared, share, game_names)
    return page


def _render_with_quote(data, source, shared, share, game_names):
    recording = hero_voice(data, source)
    if recording:
        data = {**data, "quote": recording[0]}
    files = assets(data, source, shared)
    meta = json.loads((source / "sound/source.json").read_text())
    tracks = {}
    for cue in ("click", "switch", "confirm", "cancel", "valley"):
        raw = (source / f"sound/{cue}.mp3").read_bytes()
        if hashlib.sha256(raw).hexdigest() != meta[cue]["sha256"]:
            raise ValueError("请核对音频与素材清单")
        tracks[cue] = raw
    if recording:
        tracks["voice"] = recording[1]
    sounds = {
        cue: (
            external(shared, raw, "mp3")
            if shared
            else "data:audio/mpeg;base64," + encoded(raw)
        )
        for cue, raw in tracks.items()
    }

    def resource(path, suffix):
        raw = path.read_bytes()
        return external(shared, raw, suffix) if shared else encoded(raw)

    clip = source / "routes" / (str(data["primary"]) + ".mp4")
    loop = source / "routes/roam.mp4"

    if data.get("gameAvatar") and not re.fullmatch(
        "data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/]+=*", data["gameAvatar"]
    ):
        raise ValueError("游戏头像必须是内嵌图片")
    src = (TEMPLATES / "shell.html").read_text()
    src = src.replace("@@PANEL@@", (TEMPLATES / "panel.css").read_text())
    src = src.replace("@@MATCH_STYLE@@", (TEMPLATES / "matches.css").read_text())
    code = "\n".join((TEMPLATES / (name + ".js")).read_text() for name in SCRIPTS)
    units = (TEMPLATES / "units.js").read_text()
    units = units.replace(
        "@@UNIT_INDEX@@",
        packed(json.loads((source / "units/catalog.json").read_text())),
    )
    units = units.replace(
        "@@UNIT_BYTES@@", encoded((source / "units/geometry.lz4").read_bytes())
    )
    crowns = packed(json.loads((source / "map/landmarks.json").read_text()))
    teammates = [
        (game_names or {}).get(mate["name"], "")
        for mate in data["sections"][3]["rows"][:3]
    ]
    code = (
        f"const sharing={packed(share_info(share))};\n"
        f"const printedMates={packed(teammates)};\n"
        f"const matchArt={packed(list_avatars(data, source, shared, files))};\n"
        f"const crowns={crowns};\n{units}\n{code}"
    )
    if share:
        # The local HTML uses the exact same online battle viewer as the site.
        origin = share.split("/2026-report?", 1)[0]
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+", origin):
            raise ValueError("Invalid battle viewer origin")
        src = src.replace(
            "form-action 'none'",
            f"frame-src {origin}/annual/battle; form-action 'none'",
        )
    if shared and share:
        src = src.replace("base-uri 'none'", "base-uri 'self'").replace(
            "<title>", '<base href="/annual/"><title>'
        )
    font = TTFont(FONT / "NotoSansSC-VF.ttf", recalcTimestamp=False)
    opt = subset.Options()
    opt.hinting = False
    sub = subset.Subsetter(options=opt)
    words = packed(
        {k: v for k, v in data.items() if k not in ("gameAvatar", "battles")}
    )
    words += packed({k: v for k, v in data.get("battles", {}).items() if k != "games"})
    sub.populate(text=src + code + words + "".join(chr(i) for i in range(32, 127)))
    sub.subset(font)
    font.flavor = "woff2"
    buf = io.BytesIO()
    font.save(buf)
    strokes = json.loads((source / "brush.json").read_text())
    used = set(words + code)
    if shared:
        src = src.replace("data:font/woff2;base64,@@FONT@@", "@@FONT@@")
    parts = data["sections"]
    ui_font = TTFont(source / "ui/GameFont.ttf", recalcTimestamp=False)
    if ui_font["OS/2"].fsType & (0x2 | 0x100 | 0x200):
        raise ValueError("GameFont 不支持当前的嵌入方式")
    ui = io.BytesIO()
    buttons = (
        "竞猜模式浏览模式跳过全部位重看保存海报同队簿人查看详情队友月份中路打野游走发育对抗"
        + "战报序章常玩分路月度战绩开局时段本命英雄最长连胜高光时刻默契搭档同队记录英雄组合五人阵容同队日历"
        + "排位赛双排三排五排巅峰赛战队赛全年对局列表下一题对手底蕴"
        + "换队友每月场次同队表现对局明细本局详情比赛类型发送返回筛选更多按时长由近到远"
        + "上一页下一页年度战报个人英雄组合问 AI查询离线汇总返回确定取消开启声音分路名场面阵容"
        + "总局数按胜场次排序选择常用常搭档连胜同队日历本命五人组夜场开了几局对战日历"
        + "今年最高伤害多少局谁拿了哪几天一起打的最多评分胜率英雄出装这双方底蕴较低时对面"
        + "看战绩人数谁和我方输赢功战局重试天数各队友及全员个人排行共装备参团保存图片"
        + " ".join(v["name"] for v in parts[3]["rows"])
        + " ".join(v["name"] for v in parts[1]["rows"])
        + "".join(chr(i) for i in range(32, 127))
        + "，。·…×月点和同队搭档用"
    )
    us = subset.Subsetter(options=opt)
    us.populate(text=buttons)
    us.subset(ui_font)
    ui_font.flavor = "woff2"
    ui_font.save(ui)
    values = {
        "BUTTON": external(shared, ui.getvalue(), "woff2")
        if shared
        else "data:font/woff2;base64," + encoded(ui.getvalue()),
        "FONT": external(shared, buf.getvalue(), "woff2")
        if shared
        else encoded(buf.getvalue()),
        "RELIEF": resource(source / "map/valley.lz4", "lz4"),
        "SOUNDS": packed(sounds),
        "DESCENT": resource(clip, "mp4"),
        "ROAM": resource(loop, "mp4"),
        "DUELS": packed(
            {
                str(n): resource(source / f"routes/duel-{n}.mp4", "mp4")
                for n in (0, 2, 3)
            }
        ),
        "BRUSH": packed({k: v for k, v in strokes.items() if k in used}),
        "FILES": packed(files),
        "LIC": (FONT / "OFL.txt").read_text()
        + "\n"
        + (source / "brush-license.txt").read_text(),
        "CODE": code,
        "DATA": packed(data),
        "COUNT": str(len(data["sections"][1]["rows"])),
        "TITLE": html.escape(data["title"]),
        "GAME": html.escape(data["gameName"], quote=True),
    }
    return re.sub(r"@@(\w+)@@", lambda m: values[m[1]], src), data.get("quote")


def _inline(page, directory):
    page = page.replace('<base href="/annual/">', "").replace(
        "base-uri 'self'", "base-uri 'none'"
    )

    def inline(match):
        path = match[0]
        raw = (directory / path).read_bytes()
        if reports.digest(raw) != Path(path).stem:
            raise ValueError("Media digest mismatch")
        kind = match[1]
        prefix = "" if kind in ("lz4", "mp4") else f"data:{reports.MEDIA[kind]};base64,"
        return prefix + encoded(raw)

    return re.sub(
        r"assets/[0-9a-f]{64}[.](mp4|mp3|lz4|woff2|webp|jpeg|png)", inline, page
    )


def build(inputs, source, output, offline=None, public_origin=None):
    info = json.loads((inputs / "index.json").read_text())
    records = info["profiles"]
    if not records or not re.fullmatch(reports.DIGEST, info["roster"]):
        raise ValueError("Missing player scope")
    keys = info.get("keys", {})
    grants = info.get("annualGrants", {})
    if not isinstance(grants, dict) or any(
        tag not in records
        or not isinstance(grant, str)
        or not re.fullmatch(reports.DIGEST, grant)
        for tag, grant in grants.items()
    ):
        raise ValueError("Invalid annual grants")
    if public_origin and (
        set(keys) != set(records) or len(set(keys.values())) != len(records)
    ):
        raise ValueError(
            "Public reports need a distinct player key for every published role"
        )
    output.mkdir(parents=True, mode=0o700)
    (output / "pages").mkdir(mode=0o700)
    if offline:
        offline.mkdir(parents=True, mode=0o700)
        (offline / "players").mkdir(mode=0o700)
    roles = []
    profiles = {}
    game_names = {}
    snapshots = {}
    for tag, name in records.items():
        if not re.fullmatch(reports.DIGEST, tag) or name in game_names:
            raise ValueError("Invalid or ambiguous role")
        item = json.loads((inputs / (tag + ".json")).read_bytes())
        if (
            item["name"] != name
            or not isinstance(item.get("gameName"), str)
            or not item["gameName"].strip()
        ):
            raise ValueError("A verified game name is required")
        game_names[name] = item["gameName"]
        snapshots[tag] = item
    for number, (tag, name) in enumerate(records.items(), 1):
        item = snapshots[tag]
        if item["year"] != str(reports.YEAR):
            raise ValueError("Wrong report")
        heroes = item["sections"][1]["rows"]
        share = reports.share_url(public_origin, keys[tag]) if public_origin else ""
        page, quote = _render_with_quote(
            item, source, output / "assets", share, game_names
        )
        if not quote or quote["hero"] not in [v["name"] for v in heroes[:3]]:
            raise ValueError("Recheck hero quote")
        if re.search(r"@@[A-Z_]+@@|[?&](role_id|user_id|access_token)=|未知英雄", page):
            raise ValueError("Invalid private page")
        raw = page.encode()
        (output / "pages" / (tag + ".html")).write_bytes(raw)
        profiles[tag] = {
            "sha256": reports.digest(raw),
            "quote": quote,
            "gameName": item["gameName"],
        }
        if tag in grants:
            profiles[tag]["annualGrant"] = grants[tag]
        if share:
            profiles[tag]["publicKey"] = keys[tag]
        if offline:
            path = f"players/{number:02d}.html"
            (offline / path).write_bytes(_inline(page, output).encode())
            roles.append(
                {
                    "player": name,
                    "href": path,
                    "url": share,
                    "nick": item["gameName"],
                    "hero": heroes[0]["name"],
                    "icon": item.get("gameAvatar") or "",
                    "matches": item["summary"]["n"],
                }
            )
        print("Built", number, "of", len(records), flush=True)
    if offline:
        layout = (TEMPLATES / "collection.html").read_text()
        index = layout.replace("@@TOTAL@@", str(len(roles))).replace(
            "@@ROLES@@", packed(roles)
        )
        (offline / "index.html").write_bytes(index.encode())
    manifest = {
        "version": 1,
        "year": reports.YEAR,
        "enabled": True,
        "roster": info["roster"],
        "profiles": profiles,
    }
    (output / "manifest.json").write_bytes(packed(manifest).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inputs", type=Path, required=True, help="已授权的年度汇总与索引目录"
    )
    parser.add_argument("--source", type=Path, required=True, help="私有素材目录")
    parser.add_argument(
        "--public-origin",
        help="为所选角色开放年报和 AI 问答，并在导出海报中编码此 HTTPS 站点的链接",
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="全新服务器发布包目录"
    )
    parser.add_argument(
        "--offline", type=Path, help="另存本地索引与单文件 HTML 的新目录"
    )
    options = parser.parse_args()
    os.umask(0o077)
    build(**vars(options))


if __name__ == "__main__":
    main()

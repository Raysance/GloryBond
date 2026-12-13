"""Single-match QQ report for camp and archived client games."""

import logging
from math import ceil

from PIL import Image

from glorybond.rendering import battle_cards as ui
from glorybond.storage import files as zfile

SHARES = {"money": "money", "damage": "totalHeroHurtCnt", "tanked": "totalBeheroHurtCnt"}
KDA = ("killCnt", "deadCnt", "assistCnt")
HEADINGS = ((535, "KDA"), (701, "经济"), (826, "输出"), (951, "承伤"), (1091, "评分"))
SKILL_HEIGHT = 47


def _skills(player):
    return (player.get("battleRecords") or {}).get("selectedSkills") or []


def _extra_height(player):
    return ceil(len(_skills(player)) / 4) * SKILL_HEIGHT


def _team_stat(info, players, key):
    value = ui.number(info.get(key))
    if value is not None:
        return value
    values = [ui.number((p.get("battleStats") or {}).get(key)) for p in players]
    return sum(values) if values and None not in values else None


def _time_range(battle):
    start = str(battle.get("startTime") or "").strip()
    end = str(battle.get("dtEventTime") or "").strip()
    if not start or not end:
        return ("结束 " + end) if end else ("开始 " + start if start else "")
    if " " in start and start.rsplit(" ", 1)[0] == end.rsplit(" ", 1)[0]:
        end = end.rsplit(" ", 1)[-1]
    return f"{start} – {end}"


class BattleUIGenerator:
    def __init__(self):
        self._image_cache = {}

    def _download_image(self, url, size=(50, 50)):
        if not url or url.startswith("/api/placeholder/"):
            return None
        if url not in self._image_cache:
            try:
                self._image_cache[url] = zfile.load_battle_report_image(url)
            except Exception:
                self._image_cache[url] = None
        source = self._image_cache[url]
        return source.resize(size, Image.Resampling.LANCZOS) if source is not None else None

    @staticmethod
    def _grade_label(stats):
        value = stats.get("gradeGame")
        return str(stats.get("gradeDisplay") or value) if ui.number(value) is not None else ui.MISSING

    @staticmethod
    def _team_totals(players):
        return {key: _team_stat({}, players, field) for key, field in SHARES.items()}

    @staticmethod
    def _percentages(stats, totals):
        result = {}
        for key, field in SHARES.items():
            value = ui.number(stats.get(field))
            total = totals[key]
            result[key] = round(value / max(total, 1) * 100) if value is not None and total is not None else None
        return result

    @staticmethod
    def _percent_label(value):
        return f"{value}%" if value is not None else ui.MISSING

    @staticmethod
    def _find_current_player(data, current_player_id):
        players = (data.get("redRoles") or []) + (data.get("blueRoles") or [])
        for key, value in (("roleId", current_player_id), ("userId", data.get("head", {}).get("userId"))):
            if value not in (None, "", 0, "0"):
                found = next((p for p in players if str(p["basicInfo"].get(key)) == str(value)), None)
                if found is not None:
                    return found
        return next((p for p in players if p.get("basicInfo", {}).get("isMe")), None)

    def _calculate_team_percentages(self, data, current_player_id):
        p = self._find_current_player(data, current_player_id)
        if p is None:
            return dict.fromkeys(SHARES)
        team = data["redRoles"] if p in (data.get("redRoles") or []) else data["blueRoles"]
        return self._percentages(p.get("battleStats") or {}, self._team_totals(team))

    def _avatar(self, player, *, x, y, size):
        records = player.get("battleRecords") or {}
        hero = records.get("usedHero") or {}
        image = self._download_image(hero.get("heroIcon"), (size * ui.SCALE,) * 2)
        self.card.avatar(image, hero.get("heroName"), x, y, size)
        spell = self._download_image((records.get("skill") or {}).get("skillIcon"), (64, 64))
        if spell is not None:
            sx, sy = x + size * .37, y + size * .35
            self.card.dot(sx, sy, 18, "white")
            self.card.circle_image(spell, sx, sy, 31)

    def _draw_selected_skills(self, x, y, skills):
        for i, skill in enumerate(skills):
            left, top = x + i % 4 * 270, y + i // 4 * SKILL_HEIGHT
            self.card.box(left, top, 258, 39, "#e7effa", 9)
            icon = self._download_image(skill.get("sourceHeroIcon"), (64, 64))
            if icon is not None:
                self.card.circle_image(icon, left + 21, top + 19, 31)
            pad = 46 if icon is not None else 12
            self.card.text(left + pad, top + 19, skill.get("skillName") or ui.MISSING,
                           21, ui.TEXT, limit=246 - pad)

    def _kda(self, x, y, values, *, big=False):
        size, gap = (45, 14) if big else (33, 10)
        labels = [f"{values[key]:g}" if values[key] is not None else ui.MISSING for key in KDA]
        if big:
            x += (len(labels[0]) - len(labels[2])) * size * .28
        # Keep slash positions fixed for ordinary values. Tighten for unusually large counters.
        if max(map(len, labels)) > 2:
            size, gap = (36, 8) if big else (26, 5)
        offset = max(size * .8, len(labels[1]) * size * .29 + gap + size * .2)
        for sign in (-1, 1):
            self.card.text(x + sign * offset, y, "/", size - 3, "#91a2b6", 400, "c")
        for i, (key, palette) in enumerate(zip(KDA, (ui.TEAL, ui.ROSE, ui.BLUE))):
            color, _, weight = self.ranges[key].colors(values[key], palette)
            pos = x + (i - 1) * (offset + gap + size * .2)
            self.card.text(pos, y, labels[i], size, ui.INK if big else color, 650 if big else weight,
                           ("r", "c", "l")[i], 75 if big else 57)

    def _header(self, data, teams, won):
        c = self.card
        head, battle = data.get("head", {}), data.get("battle", {})
        score = [_team_stat(info, players, "killCnt") for info, players in teams]
        label, color = ("战局", ui.INK) if won is None else (("胜利", "#168264") if won else ("失败", "#c65a69"))
        c.text(61, 86, label, 66, color, 760)
        for value, x, align in zip(score, (307, 369), ("r", "l")):
            c.text(x, 86, f"{value:g}" if value is not None else ui.MISSING,
                   74 if value is None or value < 100 else 56, ui.INK, 650, align, 110)
        for dy in (-11, 11):
            c.dot(338, 86 + dy, 4.7, "#7b8a9e")
        mode = battle.get("mapName") or head.get("mapName") or ""
        seconds = ui.number(battle.get("usedTime"))
        if seconds is not None and seconds > 0:
            minutes, sec = divmod(int(seconds), 60)
            mode = f"{mode}  ·  {minutes} 分 {sec:02d} 秒"
        c.text(1138, 62, mode, 30, ui.TEXT, 560, "r", 640)
        c.text(1138, 111, _time_range(battle), 26, ui.GREY, 460, "r", 640)
        c.divider(154)
        if self.me is None:
            return
        stats = self.me.get("battleStats") or {}
        values = self.values[id(self.me)]
        shares = self._calculate_team_percentages(data, head.get("roleId"))
        self._avatar(self.me, x=112, y=235, size=108)
        name = self.me["basicInfo"].get("roleName") or head.get("roleName") or "未知玩家"
        c.text(191, 210 if stats.get("mvp") else 235, name, 37, ui.INK, ui.NAME_WEIGHT, limit=223)
        if stats.get("mvp"):
            c.mvp(228, 263)
        self._kda(548, 213, values, big=True)
        participation = ui.MISSING
        if score[0] and values["killCnt"] is not None and values["assistCnt"] is not None:
            ratio = (values["killCnt"] + values["assistCnt"]) / score[0]
            # Partial lineups may lack some team kills. Never present a rate over 100%.
            if 0 <= ratio <= 1:
                participation = "100%" if round(ratio * 100, 1) == 100 else f"{ratio:.1%}"
        for x, label, value in ((548, "KDA", ""), (761, "评分", self._grade_label(stats)),
                                (921, "参团率", participation), (1081, "输出占比", self._percent_label(shares["damage"]))):
            if value:
                c.text(x, 213, value, 46, ui.INK, 650, "c", 155)
            c.text(x, 268, label, 26, ui.GREY, 480, "c")
        self._draw_selected_skills(60, 309, _skills(self.me))

    def _draw_player_card(self, player, y):
        me = player is self.me
        c = self.card
        self._avatar(player, x=101, y=y + ui.ROW / 2, size=84)
        equips = (player.get("battleRecords") or {}).get("finalEquips") or []
        c.text(164, y + (36 if equips else 61), player["basicInfo"].get("roleName") or "未知玩家",
               30, ui.INK, ui.NAME_WEIGHT, limit=255)
        for i, equip in enumerate(equips[:6]):
            x = 182 + i * 43
            art = self._download_image((equip or {}).get("equipIcon"), (72, 72))
            if art is not None:
                c.circle_image(art, x, y + 85, 36)
            else:
                c.dot(x, y + 85, 17, "#e3e9f1")
        stats = player.get("battleStats") or {}
        values = self.values[id(player)]
        cy = y + ui.ROW / 2
        self._kda(535, cy, values)
        for key, x, palette in zip(SHARES, (701, 826, 951), (ui.GOLD, ui.CORAL, ui.BLUE)):
            c.metric(x, cy, self.ranges[key], values[key], self._percent_label(values[key]),
                     palette, me=me, width=94, size=32)
        color, _, _ = self.ranges["gradeGame"].colors(values["gradeGame"], ui.TEAL)
        c.text(1091, cy - 14 if stats.get("mvp") else cy, self._grade_label(stats), 40, color, 650, "c", 124)
        if stats.get("mvp"):
            c.mvp(1091, cy + 26)
        self._draw_selected_skills(60, y + ui.ROW - 2, _skills(player))

    def render(self, data, *, gameseq=None):
        head = data.get("head", {})
        self.me = self._find_current_player(data, head.get("roleId"))
        teams = [(data.get(side + "Team") or {}, data.get(side + "Roles") or []) for side in ("red", "blue")]
        if self.me in teams[1][1] or (self.me is None and head.get("acntCamp") is not None
                                    and str(teams[1][0].get("acntCamp")) == str(head["acntCamp"])):
            teams.reverse()
        won = head.get("gameResult")
        if won not in (True, False):
            won = teams[0][0].get("gameResult")
        if won not in (True, False):
            won = None
        self.values = {}
        heights = []
        for _, players in teams:
            totals = self._team_totals(players)
            heights.append(ui.CAP + max(len(players), 1) * ui.ROW + sum(map(_extra_height, players)))
            for player in players:
                stats = player.get("battleStats") or {}
                self.values[id(player)] = {**self._percentages(stats, totals),
                                           **{k: ui.number(stats.get(k)) for k in (*KDA, "gradeGame")}}
        self.ranges = ui.columns(list(self.values.values()), (*KDA, "gradeGame", *SHARES))
        y = ui.HEADER + _extra_height(self.me) if self.me else 172
        self.card = ui.Card(y + sum(heights) + ui.GAP + ui.FOOT, won=won)
        self._header(data, teams, won)
        for i, (info, players) in enumerate(teams):
            players = sorted(players, key=lambda p: ui.descending(self.values[id(p)]["gradeGame"]))
            positive = None if won is None else bool(won) != bool(i)
            tint = (220, 245, 232) if positive else (255, 226, 227)
            if positive is None:
                tint = (229, 234, 241)
            rows = [
                ui.Row(ui.ROW + _extra_height(p), tint, self.card.is_member(p["basicInfo"]), p is self.me)
                for p in players
            ]
            self.card.team(y, i, HEADINGS if players else (), rows)
            money = _team_stat(info, players, "money")
            towers = ui.number(info.get("towerCnt"))
            if money is not None:
                self.card.text(188, y + ui.CAP / 2, f"经济 {money / 1000:.1f}k", 24, ui.GREY, 480, limit=145)
            if towers is not None:
                self.card.text(346, y + ui.CAP / 2, f"推塔 {towers:g}", 24, ui.GREY, 480, limit=100)
            y += ui.CAP
            for player in players:
                self._draw_player_card(player, y)
                y += ui.ROW + _extra_height(player)
            y += ui.GAP if players else ui.ROW + ui.GAP
        if gameseq is None:
            gameseq = data.get("gameSeq", data.get("GameSeq", data.get("battle", {}).get("gameSeq")))
        return self.card.finish(gameseq)

    def generate_battle_image(self, json_path, output_path, *, gameseq=None):
        try:
            source = zfile.readerl(json_path)
            image = self.render(source.get("data", source), gameseq=gameseq)
            zfile.save_pil_image(image, output_path, format="PNG")
            return True
        except Exception:
            logging.exception("战局图片生成失败")
            return False


def generate_battle_ui_image(json_path, output_path, *, gameseq=None):
    return BattleUIGenerator().generate_battle_image(json_path, output_path, gameseq=gameseq)


if __name__ == "__main__":
    import sys
    raise SystemExit(0 if generate_battle_ui_image(*sys.argv[1:3]) else 1)

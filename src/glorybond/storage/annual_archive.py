"""Compile fixed, authorized 5v5 projections for a single annual report.

The application uses its read-only semantic SQL, never model text. No per-role
settings or connection state are written to the shared chat worker.
"""

import datetime as dt
import json
import time
from contextlib import contextmanager

from glorybond.agent import remote_worker as db
from glorybond.agent.tools import sql_validation as guard
from glorybond.agent.tools.reference_data import ReferenceData
from glorybond.config.players import load_players
from glorybond.storage.annual_reports import YEAR, check_access

CN = dt.timezone(dt.timedelta(hours=8))


def lane(code):
    return {"0": "对抗路", "1": "中路", "2": "发育路", "3": "打野", "4": "游走"}.get(
        str(code)
    )


class AnnualArchive:
    def __init__(self, root, values, key, dsn, *, annual_grant=""):
        def js(path):
            return json.loads(
                (root / "resources/agent" / path).read_text(encoding="utf-8")
            )

        players = load_players(values)
        check_access(key, players[key], annual_grant)
        self.key = key
        self.roster = {k: v["nickname"] for k, v in players.items() if v["ai_chat"]}
        ref = ReferenceData(
            js("reference_data/manifest.json"), values, source="config.yaml"
        )
        bindings = ref.game_scope()
        if annual_grant:
            # Only this report's own archived participant row is additionally
            # visible to these fixed queries. Never alter the shared registry.
            bindings = [
                {**row, "ai_chat": True} if row["player_key"] == key else row
                for row in bindings
            ]
        self.hero_names = {
            v["id"]: v["name"]
            for v in ref.catalogs["heroes"]["records"]
            if v["id"].isdigit()
        }
        self.heroes = set(self.hero_names.values())
        self.icons = {}
        for icon, name in self.hero_names.items():
            if int(icon) > 0:
                self.icons.setdefault(name, set()).add(icon)
        catalog = js("hok_sql/catalog.json")
        power = js("power_sql/catalog.json")
        self.context = {
            "env": {"HOK_CHAT_READONLY_DSN": dsn},
            "cfg": {"AgentSQL": {"statement_timeout_ms": 14000}},
            "validation": vars(guard),
            "definitions": {**js("hok_sql/views.json"), **js("power_sql/views.json")},
            "catalogs": {"hok_sql": catalog, "power_sql": power},
        }
        scope = guard.normalize_game_scope(
            {
                "start_at": f"{YEAR}-01-01T00:00:00+08:00",
                "end_at": f"{YEAR + 1}-01-01T00:00:00+08:00",
            }
        )

        def select(template, catalog=catalog, params=None):
            q = guard.validate_readonly_sql(
                template,
                {"me": key} if params is None else params,
                allowed_tables=catalog["tables"],
                column_usage={
                    **catalog.get("column_usage", {}),
                    **guard.game_scope_column_usage(scope, catalog["tables"]),
                },
                schema_name="hok",
                json_root_owners={
                    k: {tuple(t) for t in v}
                    for k, v in catalog.get("json_root_owners", {}).items()
                },
                one_relation_per_query=True,
            )
            return db.expand_semantic_views(q, scope, bindings, context=self.context)

        self.sql = select("""SELECT b.game_seq AS seq,b.game_start_time_epoch AS start_s,b.game_time_epoch AS end_s,b.hero_name AS hero,b.player_hero_id AS icon,b.map_name AS mode,b.result AS outcome,b.game_grade AS score,b.kill_count AS kills,b.death_count AS deaths,b.assist_count AS assists,b.player_gold AS gold,b.duration_seconds AS seconds,b.is_mvp AS mvp,
        b.participant_payload -> 'battleRecords' ->> 'position' AS lane,
        b.participant_payload -> 'battleRecords' -> 'finalEquips' AS items,
        b.participant_payload -> 'battleRecords' -> 'skill' ->> 'skillName' AS skill,
        b.participant_payload -> 'battleStats' ->> 'totalHeroHurtCnt' AS damage, b.participant_payload -> 'battleStats' ->> 'totalBeheroHurtCnt' AS tank,
        b.participant_payload -> 'battleStats' ->> 'joinGamePercent' AS join_rate,b.participant_payload -> 'battleStats' ->> 'towerCnt' AS towers,
        b.participant_payload -> 'battleStats' ->> 'tripleKillCnt' AS triple, b.participant_payload -> 'battleStats' ->> 'UltraKillCnt' AS quad, b.participant_payload -> 'battleStats' ->> 'rampageCnt' AS penta,
        b.participant_payload -> 'battleStats' ->> 'healCnt' AS heal
        FROM hok.chat_player_battles AS b
        WHERE b.player_key=:me ORDER BY b.game_start_time_epoch,b.game_seq""")
        self.lineup_sql = select("""SELECT r.game_seq AS seq,r.game_time_epoch AS end_s,r.relation AS relation,
            r.participant_player_key AS mate,r.hero_name AS hero,r.hero_id AS icon,r.is_mvp AS mvp,
            r.kill_count AS kills,r.death_count AS deaths,r.assist_count AS assists,r.game_grade AS score,r.gold AS gold,
            r.position AS lane,r.skill ->> 'skillName' AS skill,r.battle_stats ->> 'totalHeroHurtCnt' AS damage,
            r.battle_stats ->> 'totalBeheroHurtCnt' AS tank,r.battle_stats ->> 'joinGamePercent' AS participation,
            r.battle_stats ->> 'towerCnt' AS towers,r.battle_stats ->> 'healCnt' AS heal
           FROM hok.chat_player_battle_roster AS r WHERE r.player_key=:me""")
        self.power_sql = select(
            """SELECT p.game_seq AS seq,p.player_key AS actor,p.hero_name AS hero,p.side AS side,p.game_time_epoch AS ts,
            p.single_level AS own,p.participant_side_level AS team,p.rival_side_level AS rival,p.hero_power AS hp,
            p.hero_win_rate AS wr,p.hero_average_score AS av,p.participant_side_tier AS own_tier,p.rival_side_tier AS enemy_tier,
            p.participant_side_is_bot AS bots,p.rival_side_is_bot AS rivals,p.match_average_level AS average,
            p.participant_payload->>'isAuth' AS auth
            FROM hok.chat_battle_power_players AS p""",
            power,
            {},
        )

    @contextmanager
    def connection(self):
        with db.db_connection(context=self.context) as conn:
            check = conn.execute("""SELECT current_user AS who, current_setting('transaction_read_only') AS ro,
                rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls AS high
                FROM pg_roles WHERE rolname=current_user""").fetchone()
            if check != {"who": "hok_chat_reader", "ro": "on", "high": False}:
                raise PermissionError("Read-only role required")
            yield conn

    def _hero(self, row):
        fallback = self.hero_names.get(str(row.get("icon")))
        hero = row.get("hero")
        return (
            fallback if fallback and (not hero or hero.startswith("未知英雄")) else hero
        )

    def _icon(self, row):
        raw = str(row.get("icon") or "")
        if raw.isdecimal() and int(raw) > 0:
            return raw
        choices = self.icons.get(row["hero"], set())
        if len(choices) != 1:
            raise ValueError("Unknown hero")
        return next(iter(choices))

    def query(self, *, through=None):
        cutoff = int(time.time())
        if through is not None:
            if through.tzinfo is None:
                raise ValueError("Cutoff must have an explicit timezone")
            cutoff = min(cutoff, int(through.timestamp()))
        with self.connection() as conn:
            games = conn.execute(
                "SELECT * FROM ("
                + self.sql
                + ") AS g WHERE end_s <= %s ORDER BY start_s,seq LIMIT 10001",
                (cutoff,),
            ).fetchall()
            actors = conn.execute(
                "SELECT * FROM ("
                + self.lineup_sql
                + ") AS g WHERE end_s <= %s LIMIT 100001",
                (cutoff,),
            ).fetchall()
        if len(games) > 10000 or len(actors) > 100000:
            raise ValueError("Oversized archive")
        teams, participants = {}, {}
        end_by_seq = {g["seq"]: g["end_s"] for g in games}
        if len(end_by_seq) != len(games):
            raise ValueError("Duplicate game")
        for p in actors:
            if p["seq"] not in end_by_seq or end_by_seq[p["seq"]] != p["end_s"]:
                continue
            name = self.roster.get(p["mate"])
            p["hero"] = self._hero(p)
            group = participants.setdefault(p["seq"], [])
            relation = p["relation"]
            if len(group) >= 10 or relation not in ("self", "teammate", "opponent"):
                raise ValueError("Ambiguous roster")
            member = {
                k: p[k]
                for k in (
                    "hero",
                    "mvp",
                    "score",
                    "kills",
                    "deaths",
                    "assists",
                    "gold",
                    "skill",
                    "damage",
                    "tank",
                    "participation",
                    "towers",
                    "heal",
                )
            }
            member.update(
                lane=lane(p["lane"]),
                relation=relation,
                name=name if relation == "teammate" else None,
            )
            group.append(member)
            if relation == "teammate" and name is not None:
                party = teams.setdefault(p["seq"], {})
                if name in party or len(party) >= 4:
                    raise ValueError("Ambiguous teammate")
                party[name] = {
                    k: member[k]
                    for k in (
                        "hero",
                        "mvp",
                        "score",
                        "kills",
                        "deaths",
                        "assists",
                        "gold",
                    )
                }
                if through is not None:
                    party[name]["icon"] = self._icon(p)
        for row in games:
            seq = row.pop("seq")
            row["start"] = dt.datetime.fromtimestamp(row["start_s"], CN)
            row["lane"] = lane(row["lane"])
            row["hero"] = self._hero(row)
            row["team"] = teams.get(seq, {})
            if through is not None:
                row["icon"] = self._icon(row)
                row["mates"] = tuple(sorted(row["team"]))
            row["_match"] = seq
            row["players"] = participants.get(seq, [])
            raw = row.pop("items", None) or []
            row["items"] = [
                v["equipName"]
                for v in raw
                if isinstance(v, dict) and v.get("equipName")
            ]
        return games

    def powers(self, games):
        """Scope even the fixed power query to this report's verified match keys."""
        keys = {r["_match"]: r for r in games}
        if not keys:
            return {}
        cutoff = int(time.time())
        with self.connection() as conn:
            # Local to this transaction. Avoid the expensive repeated nested scan of
            # participant history. The bot's definitions and database are unchanged.
            conn.execute("SET LOCAL enable_nestloop=off")
            conn.execute("SET LOCAL work_mem='16MB'")
            data = conn.execute(
                "SELECT * FROM ("
                + self.power_sql
                + ") AS evaluated WHERE seq=ANY(%s) AND ts<=%s LIMIT 100001",
                (list(keys), cutoff),
            ).fetchall()
        if len(data) > 100000:
            raise ValueError("Oversized power archive")
        by_game = {}
        for p in data:
            seq = p.pop("seq")
            if seq not in keys:
                raise PermissionError("Foreign game")
            # A power clock can be the earliest archived perspective of the same game.
            # Link by the trusted game key and require the report's own player and hero.
            p.pop("ts")
            p["me"] = p.pop("actor") == self.key
            by_game.setdefault(seq, []).append(p)
        return {
            seq: group
            for seq, group in by_game.items()
            if len(group) <= 10
            and sum(p["me"] for p in group) == 1
            and any(p["me"] and p["hero"] == keys[seq]["hero"] for p in group)
        }

    def latest(self):
        with self.connection() as conn:
            meta = conn.execute(
                "SELECT count(*) AS size,max(end_s) AS last FROM ("
                + self.sql
                + ") AS games WHERE end_s<=%s",
                (int(time.time()),),
            ).fetchone()
        return meta["size"], meta["last"]

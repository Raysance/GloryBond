"""PostgreSQL data access for structured HOK history data."""

from glorybond.common import *
from glorybond.config.settings import postgres_dsn


def _connect():
    if not postgres_dsn:
        raise ValueError("HOK_DATABASE_DSN is not configured")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ModuleNotFoundError as exc:
        raise RuntimeError("PostgreSQL driver is unavailable; install psycopg[binary]") from exc
    return psycopg.connect(postgres_dsn, row_factory=dict_row)


def _jsonb(value):
    from psycopg.types.json import Jsonb

    return Jsonb(value)


def _as_int(value):
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_float(value):
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _date_text(value):
    if value is None:
        return None
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    return str(value)[:10]


def ping():
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 AS ok")
            return cursor.fetchone()["ok"] == 1


def service_health_ping(*, readonly=False, timeout=4):
    """Probe each configured database identity without touching business tables."""
    import math
    import psycopg
    from glorybond.config.settings import chat_readonly_dsn

    dsn = chat_readonly_dsn if readonly else postgres_dsn
    if not dsn:
        return "warn", "未配置只读数据库身份"
    with psycopg.connect(dsn, connect_timeout=max(2, math.ceil(timeout)),
                          options=f"-c statement_timeout={int(timeout * 1000)} -c default_transaction_read_only=on") as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            if cursor.fetchone()[0] != 1:
                return "error", "SELECT 1 返回异常"
    return "ok", "只读 SELECT 1 通过"


def execute_schema(schema_sql):
    if not str(schema_sql or "").strip():
        raise ValueError("database schema is empty")
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(schema_sql)


def import_archive_payload(descriptor, payload):
    kind = descriptor["kind"]
    source_path = descriptor["source_path"]
    if kind == "history":
        return replace_history_date(descriptor["date"], payload, source_path)
    if kind == "battle":
        return upsert_battle_detail(descriptor["game_seq"], payload, source_path)
    if kind == "personal":
        return upsert_personal_snapshot(descriptor["date"], descriptor["user_id"], payload, source_path)
    if kind == "power":
        return upsert_battle_power(descriptor["game_seq"], payload, source_path)
    if kind == "hero_tier":
        return replace_hero_tier_date(descriptor["date"], payload, source_path)
    if kind == "hero_rank":
        return replace_hero_rank_date(descriptor["date"], payload, source_path)
    raise ValueError(f"unsupported archive kind: {kind}")


def replace_history_date(snapshot_date, players, source_path=None):
    """Atomically replace one daily aggregate and its normalized battle rows."""
    if not isinstance(players, list):
        raise ValueError("history payload must be a list")
    snapshot_date = _date_text(snapshot_date)
    player_count = 0
    battle_count = 0
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM hok.history_players WHERE snapshot_date = %s", (snapshot_date,))
            for player_index, player in enumerate(players):
                if not isinstance(player, dict):
                    continue
                player_key = str(player.get("key") or player.get("id") or f"unknown-{player_index}")
                user_id = _as_int(player.get("id"))
                role_id = _as_int(player.get("roleid"))
                cursor.execute(
                    """
                    INSERT INTO hok.history_players (
                        snapshot_date, player_key, player_index, user_id, role_id, nickname,
                        rank_name, rank_star, star, star_up, today_num, total_num, visible,
                        map_count, peak_up, gaming_info, payload, source_path, updated_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, now()
                    )
                    """,
                    (
                        snapshot_date,
                        player_key,
                        player_index,
                        user_id,
                        role_id,
                        player.get("nickname"),
                        player.get("rank_name") or player.get("rank"),
                        _as_int(player.get("rank_star")) if player.get("profile_available", True) else None,
                        _as_int(player.get("star")) if player.get("profile_available", True) else None,
                        _as_int(player.get("star_up")) if player.get("profile_available", True) else None,
                        _as_int(player.get("today_num")),
                        _as_int(player.get("total_num")),
                        player.get("visible") if isinstance(player.get("visible"), bool) else None,
                        _jsonb(player.get("map_cnt") or {}),
                        _jsonb(player.get("peak_up") or []),
                        _jsonb(player.get("gaming_info") or {}),
                        _jsonb(player),
                        source_path,
                    ),
                )
                player_count += 1
                details = player.get("details") or []
                if not isinstance(details, list):
                    continue
                for detail_index, detail in enumerate(details):
                    if not isinstance(detail, dict):
                        continue
                    cursor.execute(
                        """
                        INSERT INTO hok.battle_records (
                            snapshot_date, player_key, player_index, detail_index, user_id, role_id,
                            game_seq, game_time_label, game_time_epoch, hero_name, map_name,
                            map_type, star_after_game, peak_grade_after, peak_grade_before,
                            kill_count, death_count, assist_count, result, game_grade,
                            duration_seconds, params, others, payload
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s,
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s
                        )
                        """,
                        (
                            snapshot_date,
                            player_key,
                            player_index,
                            detail_index,
                            user_id,
                            role_id,
                            _as_int(detail.get("GameSeq")),
                            detail.get("GameTime"),
                            _as_int(detail.get("GameTime_Timestamp")),
                            detail.get("HeroName"),
                            detail.get("MapName"),
                            _as_int(detail.get("MapType")),
                            _as_int(detail.get("StarAfterGame")) if detail.get("Source") != "player_client" else None,
                            _as_int(detail.get("PeakGradeAfterGame")) if detail.get("Source") != "player_client" else None,
                            _as_int(detail.get("PeakGradeBeforeGame")) if detail.get("Source") != "player_client" else None,
                            _as_int(detail.get("KillCnt")) if "击杀" not in detail.get("DataMissing", []) else None,
                            _as_int(detail.get("DeadCnt")) if "死亡" not in detail.get("DataMissing", []) else None,
                            _as_int(detail.get("AssistCnt")) if "助攻" not in detail.get("DataMissing", []) else None,
                            detail.get("Result"),
                            _as_float(detail.get("GameGrade")) if not detail.get("GradeMissing") else None,
                            _as_int(detail.get("Duration_Second")),
                            _jsonb(detail.get("Params") or {}),
                            _jsonb(detail.get("Others")) if detail.get("Others") is not None else None,
                            _jsonb(detail),
                        ),
                    )
                    battle_count += 1
    return {"players": player_count, "battles": battle_count}


def read_history_date(snapshot_date):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT payload
                FROM hok.history_players
                WHERE snapshot_date = %s
                ORDER BY player_index
                """,
                (_date_text(snapshot_date),),
            )
            return [row["payload"] for row in cursor.fetchall()]


def list_history_dates_descending(start_date=None):
    query = "SELECT DISTINCT snapshot_date FROM hok.history_players"
    params = []
    if start_date:
        query += " WHERE snapshot_date >= %s"
        params.append(_date_text(start_date))
    query += " ORDER BY snapshot_date DESC"
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(query, params)
            return [row["snapshot_date"].isoformat() for row in cursor.fetchall()]


def read_latest_player_activity(player_names, *, before_epoch):
    """Read latest saved timestamps in one batch, without loading battle payloads."""
    if not player_names:
        return {}
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH latest AS (
                    SELECT DISTINCT ON (player_key)
                        player_key, nickname, visible, snapshot_date
                    FROM hok.history_players
                    WHERE player_key = ANY(%s)
                    ORDER BY player_key, snapshot_date DESC
                ), activity AS (
                    SELECT player_key, max(game_time_epoch) AS last_game_epoch
                    FROM hok.battle_records
                    WHERE player_key = ANY(%s) AND game_time_epoch > 0
                        AND game_time_epoch <= %s
                    GROUP BY player_key
                )
                SELECT latest.*, activity.last_game_epoch
                FROM latest LEFT JOIN activity USING (player_key)
                """,
                (list(player_names), list(player_names), int(before_epoch)),
            )
            return {row["player_key"]: row for row in cursor.fetchall()}


def fetch_history(userid=None, start_date=None, end_date=None, filter_official=True):
    """Return the legacy {player_key: [battle]} shape using indexed rows."""
    conditions = ["snapshot_date BETWEEN %s AND %s"]
    params = [_date_text(start_date), _date_text(end_date)]
    if userid is not None:
        conditions.append("user_id = %s")
        params.append(_as_int(userid))
    if filter_official:
        conditions.append("map_name ~ '(排位|巅峰|战队)'")
        conditions.append("lower(coalesce(map_name, '')) !~ '(1v1|2v2|3v3)'")
    where_sql = " AND ".join(conditions)
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT count(DISTINCT snapshot_date) AS duration
                FROM hok.history_players
                WHERE snapshot_date BETWEEN %s AND %s
                """,
                (_date_text(start_date), _date_text(end_date)),
            )
            duration = int(cursor.fetchone()["duration"] or 0)
            cursor.execute(
                f"""
                SELECT player_key, payload
                FROM hok.battle_records
                WHERE {where_sql}
                ORDER BY snapshot_date DESC, player_key, detail_index DESC
                """,
                params,
            )
            histories = {}
            for row in cursor.fetchall():
                histories.setdefault(row["player_key"], []).append(row["payload"])
    return histories, duration


def latest_rank_star_before(user_id, before_date, role_id):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT star_after_game
                FROM hok.battle_records
                WHERE user_id = %s AND role_id = %s
                  AND snapshot_date <= %s
                  AND map_type = 1
                  AND star_after_game IS NOT NULL
                ORDER BY snapshot_date DESC, detail_index DESC
                LIMIT 1
                """,
                (_as_int(user_id), _as_int(role_id), _date_text(before_date)),
            )
            row = cursor.fetchone()
            return row["star_after_game"] if row else None


def upsert_battle_detail(game_seq, payload, source_path=None):
    if not isinstance(payload, dict):
        raise ValueError("battle detail payload must be an object")
    game_seq = _as_int(game_seq)
    if game_seq is None:
        raise ValueError("battle detail is missing game_seq")
    battle = payload.get("battle") or {}
    roles = list(payload.get("redRoles") or []) + list(payload.get("blueRoles") or [])
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO hok.battle_details (
                    game_seq, game_type, map_name, event_time_label, start_time_label,
                    duration_seconds, payload, source_path, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (game_seq) DO UPDATE SET
                    game_type = EXCLUDED.game_type,
                    map_name = EXCLUDED.map_name,
                    event_time_label = EXCLUDED.event_time_label,
                    start_time_label = EXCLUDED.start_time_label,
                    duration_seconds = EXCLUDED.duration_seconds,
                    payload = EXCLUDED.payload,
                    source_path = EXCLUDED.source_path,
                    updated_at = now()
                """,
                (
                    game_seq,
                    _as_int(battle.get("gameType")),
                    battle.get("mapName"),
                    battle.get("dtEventTime"),
                    battle.get("startTime"),
                    _as_int(battle.get("usedTime")),
                    _jsonb(payload),
                    source_path,
                ),
            )
            cursor.execute("DELETE FROM hok.battle_participants WHERE game_seq = %s", (game_seq,))
            for participant_index, role in enumerate(roles):
                if not isinstance(role, dict):
                    continue
                basic = role.get("basicInfo") or {}
                stats = role.get("battleStats") or {}
                records = role.get("battleRecords") or {}
                hero = records.get("usedHero") or {}
                cursor.execute(
                    """
                    INSERT INTO hok.battle_participants (
                        game_seq, participant_index, camp, role_id, user_id, role_name,
                        hero_id, hero_name, kill_count, death_count, assist_count,
                        game_grade, gold, payload
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        game_seq,
                        participant_index,
                        str(basic.get("acntCamp")) if basic.get("acntCamp") is not None else None,
                        _as_int(basic.get("roleId")),
                        _as_int(basic.get("userId")),
                        basic.get("roleName"),
                        _as_int(hero.get("heroId")),
                        hero.get("heroName"),
                        _as_int(stats.get("killCnt")),
                        _as_int(stats.get("deadCnt")),
                        _as_int(stats.get("assistCnt")),
                        _as_float(stats.get("gradeGame")),
                        _as_int(stats.get("money")),
                        _jsonb(role),
                    ),
                )
    return {"battle_details": 1, "participants": len(roles)}


def read_battle_evaluation_icons(user_id, role_id, game_seqs):
    """Only project the requested participant's badge from previously archived games."""
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT b.game_seq, COALESCE(p.payload #>> '{battleStats,evaluateIconV3}', (
                    SELECT game->>'evaluateUrlV3'
                    FROM hok.personal_snapshots s
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE WHEN jsonb_typeof(s.payload #> '{btlist,list}') = 'array'
                             THEN s.payload #> '{btlist,list}' ELSE '[]'::jsonb END
                    ) AS game
                    WHERE s.snapshot_date = b.snapshot_date AND s.user_id = b.user_id
                      AND s.target_role_id = b.role_id AND ltrim(game->>'gameSeq', '0') = b.game_seq::text
                    LIMIT 1
                )) AS icon
                FROM hok.battle_records b
                LEFT JOIN hok.battle_participants p
                  ON p.game_seq = b.game_seq AND p.user_id = b.user_id AND p.role_id = b.role_id
                WHERE b.user_id = %s AND b.role_id = %s AND b.game_seq = ANY(%s::bigint[])
                """,
                (user_id, role_id, game_seqs),
            )
            return {row["game_seq"]: row["icon"] for row in cursor.fetchall()}


def read_battle_detail(game_seq):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM hok.battle_details WHERE game_seq = %s",
                (_as_int(game_seq),),
            )
            row = cursor.fetchone()
            return row["payload"] if row else None


def battle_detail_exists(game_seq):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT EXISTS(SELECT 1 FROM hok.battle_details WHERE game_seq = %s) AS found",
                (_as_int(game_seq),),
            )
            return bool(cursor.fetchone()["found"])


def upsert_personal_snapshot(snapshot_date, user_id, payload, source_path=None):
    if not isinstance(payload, dict):
        raise ValueError("personal snapshot payload must be an object")
    btlist = payload.get("btlist") or {}
    profile = payload.get("profile") or {}
    target_role_id = profile.get("targetRoleId")
    if target_role_id is None:
        roles = profile.get("roleList") or []
        target_role_id = roles[0].get("roleId") if roles and isinstance(roles[0], dict) else None
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO hok.personal_snapshots (
                    snapshot_date, user_id, target_role_id, invisible, is_gaming,
                    battle_count, payload, source_path, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (snapshot_date, user_id, target_role_id) DO UPDATE SET
                    invisible = EXCLUDED.invisible,
                    is_gaming = EXCLUDED.is_gaming,
                    battle_count = EXCLUDED.battle_count,
                    payload = EXCLUDED.payload,
                    source_path = EXCLUDED.source_path,
                    updated_at = now()
                """,
                (
                    _date_text(snapshot_date),
                    _as_int(user_id),
                    _as_int(target_role_id),
                    btlist.get("invisible") if isinstance(btlist.get("invisible"), bool) else None,
                    btlist.get("isGaming") if isinstance(btlist.get("isGaming"), bool) else None,
                    len(btlist.get("list") or []),
                    _jsonb(payload),
                    source_path,
                ),
            )
    return {"personal_snapshots": 1}


def read_personal_snapshot(snapshot_date, user_id, role_id, *, allow_unassigned=False):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT payload
                FROM hok.personal_snapshots
                WHERE snapshot_date = %s AND user_id = %s
                  AND (target_role_id = %s OR (%s AND target_role_id IS NULL))
                ORDER BY target_role_id NULLS LAST
                LIMIT 1
                """,
                (_date_text(snapshot_date), _as_int(user_id), _as_int(role_id), allow_unassigned),
            )
            row = cursor.fetchone()
            return row["payload"] if row else None


def read_latest_client_snapshot(snapshot_date, user_id, target_role_id):
    """Read the latest saved client window for this exact camp account/role."""
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT payload
                FROM hok.personal_snapshots
                WHERE user_id = %s AND target_role_id = %s AND snapshot_date <= %s
                  AND EXISTS (
                    SELECT 1 FROM jsonb_array_elements(
                      CASE WHEN jsonb_typeof(payload->'btlist'->'list') = 'array'
                           THEN payload->'btlist'->'list' ELSE '[]'::jsonb END
                    ) AS item WHERE item->>'clientOnly' = 'true'
                  )
                ORDER BY snapshot_date DESC
                LIMIT 1
                """,
                (_as_int(user_id), _as_int(target_role_id), _date_text(snapshot_date)),
            )
            row = cursor.fetchone()
            return row["payload"] if row else None


def iter_client_battle_snapshots(*, start_date=None, end_date=None):
    conditions = ["EXISTS (SELECT 1 FROM jsonb_array_elements(payload->'btlist'->'list') AS item WHERE item->>'clientOnly' = 'true')"]
    params = []
    for bound, operator in ((start_date, ">="), (end_date, "<=")):
        if bound is not None:
            conditions.append(f"snapshot_date {operator} %s")
            params.append(_date_text(bound))
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT snapshot_date, user_id, target_role_id, payload FROM hok.personal_snapshots WHERE "
                           + " AND ".join(conditions) + " ORDER BY snapshot_date, user_id", tuple(params))
            while batch := cursor.fetchmany(16):
                yield from batch


def upsert_battle_power(game_seq, payload, source_path=None):
    if not isinstance(payload, dict):
        raise ValueError("battle power payload must be an object")
    game_seq = _as_int(game_seq or payload.get("GameSeq"))
    if game_seq is None:
        raise ValueError("battle power payload is missing GameSeq")
    my_side = payload.get("mySide") or {}
    opponent_side = payload.get("opSide") or {}
    players = payload.get("players") or []
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO hok.battle_power (
                    game_seq, role_id, map_name, game_result, game_time, evaluated_at,
                    my_side_level, opponent_side_level, my_side_tier, opponent_side_tier,
                    payload, source_path, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (game_seq) DO UPDATE SET
                    role_id = EXCLUDED.role_id,
                    map_name = EXCLUDED.map_name,
                    game_result = EXCLUDED.game_result,
                    game_time = EXCLUDED.game_time,
                    evaluated_at = EXCLUDED.evaluated_at,
                    my_side_level = EXCLUDED.my_side_level,
                    opponent_side_level = EXCLUDED.opponent_side_level,
                    my_side_tier = EXCLUDED.my_side_tier,
                    opponent_side_tier = EXCLUDED.opponent_side_tier,
                    payload = EXCLUDED.payload,
                    source_path = EXCLUDED.source_path,
                    updated_at = now()
                """,
                (
                    game_seq,
                    _as_int(payload.get("roleid")),
                    payload.get("mapName"),
                    str(payload.get("gameResult")) if payload.get("gameResult") is not None else None,
                    str(payload.get("gameTime")) if payload.get("gameTime") is not None else None,
                    payload.get("evaluatedAt"),
                    _as_float(my_side.get("level")),
                    _as_float(opponent_side.get("level")),
                    _as_float(my_side.get("tier")),
                    _as_float(opponent_side.get("tier")),
                    _jsonb(payload),
                    source_path,
                ),
            )
            cursor.execute("DELETE FROM hok.battle_power_players WHERE game_seq = %s", (game_seq,))
            for participant_index, player in enumerate(players):
                if not isinstance(player, dict):
                    continue
                cursor.execute(
                    """
                    INSERT INTO hok.battle_power_players (
                        game_seq, participant_index, role_id, user_id, nickname, side,
                        hero_name, hero_power, hero_win_rate, hero_average_score,
                        single_level, payload
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        game_seq,
                        participant_index,
                        _as_int(player.get("roleId")),
                        _as_int(player.get("userId")),
                        player.get("nickname"),
                        player.get("side"),
                        player.get("heroName"),
                        _as_int(player.get("heroPower")),
                        _as_float(player.get("heroWinRate")),
                        _as_float(player.get("heroAvgScore")),
                        _as_float(player.get("singleLevel")),
                        _jsonb(player),
                    ),
                )
    return {"battle_power": 1, "battle_power_players": len(players)}


def read_battle_power(game_seq):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM hok.battle_power WHERE game_seq = %s",
                (_as_int(game_seq),),
            )
            row = cursor.fetchone()
            return row["payload"] if row else None


def battle_power_exists(game_seq):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT EXISTS(SELECT 1 FROM hok.battle_power WHERE game_seq = %s) AS found",
                (_as_int(game_seq),),
            )
            return bool(cursor.fetchone()["found"])


def replace_hero_tier_date(snapshot_date, payload, source_path=None):
    if not isinstance(payload, dict):
        raise ValueError("hero tier payload must be an object")
    snapshot_date = _date_text(snapshot_date)
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM hok.hero_tier_scores WHERE snapshot_date = %s", (snapshot_date,))
            for hero_name, score in payload.items():
                numeric_score = _as_float(score)
                if numeric_score is None:
                    continue
                cursor.execute(
                    """
                    INSERT INTO hok.hero_tier_scores (
                        snapshot_date, hero_name, score, source_path, updated_at
                    ) VALUES (%s, %s, %s, %s, now())
                    """,
                    (snapshot_date, str(hero_name), numeric_score, source_path),
                )
    return {"hero_tier_scores": len(payload)}


def read_hero_tier_date(snapshot_date):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT hero_name, score
                FROM hok.hero_tier_scores
                WHERE snapshot_date = %s
                ORDER BY hero_name
                """,
                (_date_text(snapshot_date),),
            )
            return {row["hero_name"]: float(row["score"]) for row in cursor.fetchall()}


def replace_hero_rank_date(snapshot_date, payload, source_path=None):
    if not isinstance(payload, dict):
        raise ValueError("hero rank payload must be an object")
    # JSON object keys are strings, while older collectors also inserted integer
    # keys into a loaded cache. Match JSON's last-value semantics before SQL so
    # one logical rank cannot collide with itself or duplicate its entries.
    ranks = {}
    for raw_id, rank_payload in payload.items():
        rank_id = _as_int(raw_id)
        if rank_id is not None and isinstance(rank_payload, dict):
            ranks[rank_id] = rank_payload
    snapshot_date = _date_text(snapshot_date)
    snapshot_count = 0
    entry_count = 0
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM hok.hero_rank_snapshots WHERE snapshot_date = %s", (snapshot_date,))
            for rank_id, rank_payload in ranks.items():
                cursor.execute(
                    """
                    INSERT INTO hok.hero_rank_snapshots (
                        snapshot_date, rank_id, title, update_time, sort_field,
                        sort_type, filter_data, payload, source_path, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                    """,
                    (
                        snapshot_date,
                        rank_id,
                        rank_payload.get("title"),
                        str(rank_payload.get("updateTime")) if rank_payload.get("updateTime") is not None else None,
                        str(rank_payload.get("sortField")) if rank_payload.get("sortField") is not None else None,
                        str(rank_payload.get("sortType")) if rank_payload.get("sortType") is not None else None,
                        _jsonb(rank_payload.get("filter") or {}),
                        _jsonb(rank_payload),
                        source_path,
                    ),
                )
                snapshot_count += 1
                entries = rank_payload.get("list") or []
                if not isinstance(entries, list):
                    continue
                for rank_index, entry in enumerate(entries):
                    if not isinstance(entry, dict):
                        continue
                    hero_info = entry.get("heroInfo") or {}
                    cursor.execute(
                        """
                        INSERT INTO hok.hero_rank_entries (
                            snapshot_date, rank_id, rank_index, hero_id, hero_name,
                            hero_career, tier_rank, ban_rate, show_rate, win_rate,
                            pick_count, ban_count, payload
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            snapshot_date,
                            rank_id,
                            rank_index,
                            _as_int(entry.get("heroId") or hero_info.get("heroId")),
                            hero_info.get("heroName"),
                            hero_info.get("heroCareer"),
                            entry.get("tRank"),
                            _as_float(entry.get("banRate")),
                            _as_float(entry.get("showRate")),
                            _as_float(entry.get("winRate")),
                            _as_int(entry.get("pick")),
                            _as_int(entry.get("ban")),
                            _jsonb(entry),
                        ),
                    )
                    entry_count += 1
    return {"hero_rank_snapshots": snapshot_count, "hero_rank_entries": entry_count}


def read_hero_rank_date(snapshot_date):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT rank_id, payload
                FROM hok.hero_rank_snapshots
                WHERE snapshot_date = %s
                ORDER BY rank_id
                """,
                (_date_text(snapshot_date),),
            )
            return {str(row["rank_id"]): row["payload"] for row in cursor.fetchall()}


def manifest_matches(source_path, source_size, source_mtime_ns):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT source_size, source_mtime_ns
                FROM hok.json_import_manifest
                WHERE source_path = %s
                """,
                (source_path,),
            )
            row = cursor.fetchone()
            return bool(
                row
                and int(row["source_size"]) == int(source_size)
                and int(row["source_mtime_ns"]) == int(source_mtime_ns)
            )


def update_manifest(source_path, data_kind, source_size, source_mtime_ns, imported_rows):
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO hok.json_import_manifest (
                    source_path, data_kind, source_size, source_mtime_ns,
                    imported_rows, imported_at
                ) VALUES (%s, %s, %s, %s, %s, now())
                ON CONFLICT (source_path) DO UPDATE SET
                    data_kind = EXCLUDED.data_kind,
                    source_size = EXCLUDED.source_size,
                    source_mtime_ns = EXCLUDED.source_mtime_ns,
                    imported_rows = EXCLUDED.imported_rows,
                    imported_at = now()
                """,
                (source_path, data_kind, int(source_size), int(source_mtime_ns), int(imported_rows)),
            )


def _normalize_group_chat_row(record, trusted_group_id=None):
    """Normalize one runtime or legacy Redis record for PostgreSQL storage."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    if not isinstance(record, dict):
        raise ValueError("group chat record must be an object")
    group_id = str(trusted_group_id if trusted_group_id is not None else record.get("group_id") or "").strip()
    message_id = str(record.get("message_id") or "").strip()
    text = str(record.get("text") or "").strip()
    if not group_id or not message_id or not text:
        raise ValueError("group_id, message_id and text are required")
    timestamp = _as_int(record.get("timestamp"))
    timezone = ZoneInfo("Asia/Shanghai")
    if timestamp is not None and timestamp > 0:
        try:
            sent_at = datetime.fromtimestamp(timestamp, timezone)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("group chat record timestamp is out of range") from exc
    else:
        try:
            sent_at = datetime.fromisoformat(str(record.get("time") or ""))
        except ValueError as exc:
            raise ValueError("group chat record requires a valid timestamp or time") from exc
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=timezone)
        timestamp = int(sent_at.timestamp())
    user_id = str(record.get("user_id") or "").strip() or None
    reply_id = str(record.get("reply_to_message_id") or "").strip() or None
    return (group_id, message_id, user_id, reply_id, sent_at, timestamp, text, dict(record))


_GROUP_CHAT_UPSERT_SQL = """
    INSERT INTO hok.group_chat_messages (
        group_id, message_id, user_id, reply_to_message_id, sent_at,
        source_timestamp, message_text, payload, updated_at
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
    ON CONFLICT (group_id, message_id) DO UPDATE SET
        user_id = EXCLUDED.user_id,
        reply_to_message_id = EXCLUDED.reply_to_message_id,
        sent_at = EXCLUDED.sent_at,
        source_timestamp = EXCLUDED.source_timestamp,
        message_text = EXCLUDED.message_text,
        payload = EXCLUDED.payload,
        updated_at = now()
"""


def upsert_group_chat_message(record, trusted_group_id=None):
    """Persist one inbound group message idempotently."""
    row = _normalize_group_chat_row(record, trusted_group_id)
    values = (*row[:-1], _jsonb(row[-1]))
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(_GROUP_CHAT_UPSERT_SQL, values)
            from glorybond.storage.chat_search import index_upserts
            index_upserts(connection, [(row[0], row[1], row[6])])
    return {"group_id": row[0], "message_id": row[1]}


def upsert_group_chat_messages(records):
    """Idempotently import a sequence of legacy group-chat records."""
    records = list(records or ())
    unique = {}
    invalid = 0
    for item in records:
        try:
            row = _normalize_group_chat_row(item)
        except (TypeError, ValueError):
            invalid += 1
            continue
        unique[(row[0], row[1])] = (*row[:-1], _jsonb(row[-1]))
    if unique:
        with _connect() as connection:
            with connection.cursor() as cursor:
                cursor.executemany(_GROUP_CHAT_UPSERT_SQL, list(unique.values()))
                from glorybond.storage.chat_search import index_upserts
                index_upserts(connection, ((r[0], r[1], r[6]) for r in unique.values()))
    return {"source_records": len(records),
            "upserted_records": len(unique), "invalid_records": invalid}


def _group_chat_record(row):
    from zoneinfo import ZoneInfo

    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    sent_at = row["sent_at"]
    if hasattr(sent_at, "astimezone"):
        time_text = sent_at.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
    else:
        time_text = str(sent_at)[:19]
    return {
        **payload,
        "group_id": str(row["group_id"]),
        "user_id": str(row["user_id"]) if row.get("user_id") not in (None, "") else "",
        "message_id": str(row["message_id"]),
        "reply_to_message_id": (str(row["reply_to_message_id"])
                                if row.get("reply_to_message_id") not in (None, "") else None),
        "time": time_text,
        "timestamp": int(row["source_timestamp"]),
        "text": str(row["message_text"]),
    }


def load_group_chat_messages(group_id, limit=None, time_start=None, time_end=None, *, user_id=None):
    """Read one trusted group's messages in chronological order."""
    clauses = ["group_id = %s"]
    params = [str(group_id)]
    if user_id is not None:
        clauses.append("user_id = %s")
        params.append(str(user_id))
    if time_start is not None:
        clauses.append("source_timestamp >= %s")
        params.append(int(time_start))
    if time_end is not None:
        clauses.append("source_timestamp <= %s")
        params.append(int(time_end))
    order = "ORDER BY source_timestamp ASC, message_order ASC"
    if limit is not None:
        if isinstance(limit, bool) or int(limit) <= 0:
            raise ValueError("limit must be a positive integer")
        order = "ORDER BY source_timestamp DESC, message_order DESC LIMIT %s"
        params.append(int(limit))
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT group_id, user_id, message_id, reply_to_message_id,
                       sent_at, source_timestamp, message_text, payload
                FROM hok.group_chat_messages
                WHERE """ + " AND ".join(clauses) + " " + order,
                tuple(params),
            )
            rows = cursor.fetchall()
    if limit is not None:
        rows.reverse()
    return [_group_chat_record(row) for row in rows]


def list_group_chat_history_groups():
    """Return SQL-backed group IDs and message counts without message bodies."""
    with _connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT group_id, count(*) AS message_count
                FROM hok.group_chat_messages
                WHERE group_id ~ '^[1-9][0-9]*$'
                GROUP BY group_id
                ORDER BY group_id::numeric
                """
            )
            return [{"group_id": str(row["group_id"]), "message_count": int(row["message_count"])}
                    for row in cursor.fetchall()]


def table_counts():
    table_names = (
        "history_players",
        "battle_records",
        "battle_details",
        "battle_participants",
        "personal_snapshots",
        "battle_power",
        "battle_power_players",
        "hero_tier_scores",
        "hero_rank_snapshots",
        "hero_rank_entries",
        "group_chat_messages",
        "json_import_manifest",
    )
    counts = {}
    with _connect() as connection:
        with connection.cursor() as cursor:
            for table_name in table_names:
                cursor.execute(f"SELECT count(*) AS count FROM hok.{table_name}")
                counts[table_name] = int(cursor.fetchone()["count"])
    return counts


def load_latest_player_client_names(role_ids):
    """Read true battle epochs, never sort yearless MM-DD display labels."""
    role_ids = [int(role) for role in role_ids]
    with _connect() as connection:
        connection.read_only = True
        rows = connection.execute("""
            WITH candidates AS (
                SELECT bp.role_id, bp.role_name AS nickname, t.epoch,
                       'battle' AS source
                FROM hok.battle_participants bp
                JOIN LATERAL (
                    SELECT max(br.game_time_epoch) AS epoch
                    FROM hok.battle_records br WHERE br.game_seq = bp.game_seq
                ) t ON t.epoch IS NOT NULL
                WHERE bp.role_id = ANY(%s) AND bp.role_name IS NOT NULL AND bp.role_name <> ''
                UNION ALL
                SELECT role_id, nickname, extract(epoch FROM snapshot_date)::bigint, 'snapshot'
                FROM hok.history_players WHERE role_id = ANY(%s)
                  AND nickname IS NOT NULL AND nickname <> ''
            )
            SELECT DISTINCT ON (role_id) role_id, nickname, epoch, source
            FROM candidates ORDER BY role_id, epoch DESC, source, nickname
        """, (role_ids, role_ids)).fetchall()
    return rows

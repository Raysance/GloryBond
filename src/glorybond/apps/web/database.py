"""PostgreSQL reads used by the HOK web service."""


def _connect(dsn):
    if not dsn:
        raise ValueError("HOK_DATABASE_DSN is not configured")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ModuleNotFoundError as exc:
        raise RuntimeError("PostgreSQL driver is unavailable; install psycopg[binary]") from exc
    return psycopg.connect(dsn, row_factory=dict_row)


def battle_at(dsn, user_id, role_id, start_minute, duration):
    """Match the minute printed in the report to a unique archived player perspective."""
    # The database indexes the end time. A player's game may have been archived
    # by a teammate, so the participant identity is authoritative here.
    end = start_minute + duration
    with _connect(dsn) as connection:
        rows = connection.execute(
            """SELECT DISTINCT r.game_seq
               FROM hok.battle_records AS r
               JOIN hok.battle_participants AS p ON p.game_seq = r.game_seq
               WHERE r.game_time_epoch >= %s AND r.game_time_epoch < %s
                 AND r.duration_seconds = %s AND p.user_id = %s AND p.role_id = %s
               LIMIT 2""",
            (end, end + 60, duration, user_id, role_id),
        ).fetchall()
    return rows[0]["game_seq"] if len(rows) == 1 else None


def annual_participant(dsn, game_seq, role_id):
    """Resolve the perspective from one archived match, including matches saved by a teammate."""
    with _connect(dsn) as connection:
        rows = connection.execute(
            """SELECT p.user_id, p.role_id, r.params,
                      EXISTS (SELECT 1 FROM hok.battle_power b
                              WHERE b.game_seq = p.game_seq) AS has_power
               FROM hok.battle_participants p
               JOIN LATERAL (
                   SELECT params FROM hok.battle_records
                   WHERE game_seq = p.game_seq
                   ORDER BY (role_id = p.role_id) DESC NULLS LAST, snapshot_date DESC
                   LIMIT 1
               ) r ON true
               WHERE p.game_seq = %s AND p.role_id = %s
               LIMIT 2""",
            (game_seq, role_id),
        ).fetchall()
    return rows[0] if len(rows) == 1 else None


def annual_player_games(dsn, person, participant, start, stop):
    """Read only games shared with the report owner, in the selected player's perspective."""
    with _connect(dsn) as connection:
        # Use the archiving player's recorded result and both camps. Decoding each full
        # ten-player battle blob here made the list many times slower than the detail.
        rows = connection.execute(
            """SELECT p.game_seq, p.role_name, p.hero_id, p.hero_name, p.game_grade,
                      p.kill_count, p.death_count, p.assist_count,
                      p.payload #>> '{basicInfo,roleIcon}' AS avatar,
                      p.payload #>> '{battleRecords,usedHero,heroIcon}' AS hero_icon,
                      p.payload #>> '{battleStats,mvp}' IN ('true','1') AS mvp,
                      d.game_type, coalesce(r.map_name, d.map_name) AS mode,
                      r.game_time_epoch AS ended, r.duration_seconds AS duration,
                      CASE WHEN p.camp IS NOT NULL AND r.camp IS NOT NULL
                           THEN ((p.camp = r.camp) = (r.result = '胜利')) END AS won
               FROM hok.battle_participants p
               JOIN hok.battle_details d ON d.game_seq = p.game_seq
               JOIN LATERAL (
                   SELECT b.game_time_epoch, b.duration_seconds, b.map_name, b.result, a.camp
                   FROM hok.battle_records b
                   JOIN hok.battle_participants a
                     ON a.game_seq = b.game_seq AND a.user_id = b.user_id AND a.role_id = b.role_id
                   WHERE b.game_seq = p.game_seq AND b.duration_seconds > 0
                     AND b.result IN ('胜利', '失败')
                     AND b.game_time_epoch - b.duration_seconds >= %s
                     AND b.game_time_epoch - b.duration_seconds < %s
                   ORDER BY (b.role_id = p.role_id) DESC NULLS LAST, b.snapshot_date DESC
                   LIMIT 1
               ) r ON true
               WHERE p.role_id = %s AND p.user_id IS NOT DISTINCT FROM %s
                 AND EXISTS (SELECT 1 FROM hok.battle_participants owner
                             WHERE owner.game_seq = p.game_seq AND owner.role_id = %s
                               AND owner.user_id = %s)
               ORDER BY r.game_time_epoch DESC, p.game_seq DESC""",
            (start, stop, participant["role_id"], participant["user_id"],
             person["role_id"], person["user_id"]),
        ).fetchall()
        if (participant["user_id"], participant["role_id"]) == (person["user_id"], person["role_id"]):
            # The owner's record may be intact even if the ten-player detail was never
            # saved. Keep that card, but never infer identities for a missing roster.
            partial = connection.execute(
                """SELECT DISTINCT ON (r.game_seq) r.game_seq, r.hero_name, r.game_grade,
                          r.kill_count, r.death_count, r.assist_count, r.map_name AS mode,
                          r.game_time_epoch AS ended, r.duration_seconds AS duration,
                          r.result = '胜利' AS won, false AS available
                   FROM hok.battle_records r
                   WHERE r.user_id = %s AND r.role_id = %s AND r.duration_seconds > 0
                     AND r.game_time_epoch - r.duration_seconds >= %s
                     AND r.game_time_epoch - r.duration_seconds < %s
                     AND r.result IN ('胜利', '失败')
                     AND NOT EXISTS (
                         SELECT 1 FROM hok.battle_participants p
                         WHERE p.game_seq = r.game_seq AND p.role_id = r.role_id AND p.user_id = r.user_id
                     )
                   ORDER BY r.game_seq, r.snapshot_date DESC""",
                (person["user_id"], person["role_id"], start, stop),
            ).fetchall()
            if partial:
                rows.extend(partial)
                rows.sort(key=lambda item: item["ended"], reverse=True)
        return rows


def fetch_battle(dsn, game_seq):
    with _connect(dsn) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM hok.battle_details WHERE game_seq = %s",
                (int(game_seq),),
            )
            row = cursor.fetchone()
            return row["payload"] if row else None


def battle_exists(dsn, game_seq):
    with _connect(dsn) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT EXISTS(SELECT 1 FROM hok.battle_details WHERE game_seq = %s) AS found",
                (int(game_seq),),
            )
            return bool(cursor.fetchone()["found"])


def ping(dsn):
    with _connect(dsn) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 AS ok")
            return cursor.fetchone()["ok"] == 1

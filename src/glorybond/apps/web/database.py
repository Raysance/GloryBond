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

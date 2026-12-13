"""Persistent, paced Camp report queue and immutable raw reports."""

from contextlib import contextmanager
from functools import lru_cache
from importlib.resources import files

from glorybond.storage import database


_NEXT_SLOT = """UPDATE hok.battle_analysis_pacing SET next_attempt_at =
    date_bin(interval '5 minutes', clock_timestamp(), timestamptz '2000-01-01 00:00:00+00')
    + interval '5 minutes'"""


@lru_cache(maxsize=1)
def ensure_schema():
    database.execute_schema(files("glorybond.storage").joinpath("sql/battle_analysis.sql").read_text())


def read_saved_analysis(game_seq, *, as_of):
    """Fixed-parameter read; no schema changes, enqueue, retry or Camp request."""
    with database._connect() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("SET LOCAL statement_timeout = '30000ms'")
        cursor.execute("""SELECT a.status, a.payload, a.captured_at, d.payload AS detail,
                (SELECT min(r.game_time_epoch - r.duration_seconds) FROM hok.battle_records r
                 WHERE r.game_seq = a.game_seq AND r.duration_seconds > 0
                   AND r.game_time_epoch > r.duration_seconds) AS game_start_time_epoch
            FROM hok.battle_analyses a LEFT JOIN hok.battle_details d USING (game_seq)
            WHERE a.game_seq = %s AND EXISTS (
                SELECT 1 FROM hok.battle_records r
                WHERE r.game_seq = a.game_seq AND r.game_time_epoch <= %s)""", (game_seq, as_of))
        return cursor.fetchone()


def enqueue_analysis(*, game_seq, snapshot_date, player_id, game_server_id, relay_server_id):
    """A completed/failed/queued match is never implicitly requested again."""
    wire_seq = str(game_seq)
    if not wire_seq.isascii() or not wire_seq.isdecimal() or int(wire_seq) <= 0:
        raise ValueError("Invalid battle analysis game sequence")
    game_seq = int(wire_seq)
    with database._connect() as connection, connection.cursor() as cursor:
        cursor.execute("""INSERT INTO hok.battle_analysis_queue
            (game_seq, snapshot_date, player_id, game_server_id, relay_server_id, request_game_seq)
            SELECT %s, %s, %s, %s, %s, %s
            WHERE NOT EXISTS (SELECT 1 FROM hok.battle_analyses WHERE game_seq = %s)
            ON CONFLICT (game_seq) DO NOTHING""",
            (game_seq, snapshot_date, str(player_id), str(game_server_id), str(relay_server_id), wire_seq, game_seq))
        queued = cursor.rowcount == 1
    return queued


def activate_batch(snapshot_date):
    """Publish only a completed export. Repeating a date cannot clear a pause."""
    with database._connect() as connection, connection.cursor() as cursor:
        cursor.execute("""UPDATE hok.battle_analysis_pacing
            SET active_snapshot_date = %s, busy_count = 0, paused_code = NULL
            WHERE active_snapshot_date IS NULL OR active_snapshot_date < %s""",
            (snapshot_date, snapshot_date))


@contextmanager
def next_analysis():
    """Reserve one wall-clock five-minute slot, then finish at most one match.

    A dedicated connection holds a session lock across the reservation commit
    and remote request. Closing it releases the lock, including after rollback
    or process loss. The committed slot survives failed writes and restarts;
    unfinished work remains pending, while reported API failures are terminal.
    """
    with database._connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(hashtext('glorybond.battle_analysis_queue'), 0) AS acquired")
        if not cursor.fetchone()["acquired"]:
            yield None
            return
        cursor.execute("""SELECT q.*, p.busy_count FROM hok.battle_analysis_queue q
            CROSS JOIN hok.battle_analysis_pacing p
            WHERE q.status = 'pending' AND p.next_attempt_at <= clock_timestamp()
              AND q.snapshot_date = p.active_snapshot_date AND p.paused_code IS NULL
              AND q.request_game_seq IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM hok.battle_analyses a WHERE a.game_seq = q.game_seq)
            ORDER BY q.queued_at, q.game_seq LIMIT 1 FOR UPDATE OF q""")
        job = cursor.fetchone()
        if job is None:
            yield None
            return
        cursor.execute(_NEXT_SLOT)
        cursor.execute("""UPDATE hok.battle_analysis_queue
            SET attempted_at = clock_timestamp() WHERE game_seq = %s""", (job["game_seq"],))
        connection.commit()

        def finish(*, payload=None, error=None, busy_count=0, paused_code=None):
            if error is not None:
                # Keep only diagnostic types/codes, never remote response bodies.
                cursor.execute("""UPDATE hok.battle_analysis_queue
                    SET status = 'failed', error_type = %s, error_code = %s
                    WHERE game_seq = %s""",
                    (type(error).__name__, paused_code or str(getattr(error, "code", ""))[:64], job["game_seq"]))
            else:
                if not isinstance(payload, (dict, list)):
                    raise ValueError("营地回顾响应须为 JSON 对象或数组")
                cursor.execute("""INSERT INTO hok.battle_analyses
                    (game_seq, snapshot_date, player_id, game_server_id, relay_server_id, status, payload)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (game_seq) DO NOTHING""",
                    (job["game_seq"], job["snapshot_date"], job["player_id"], job["game_server_id"],
                     job["relay_server_id"], "ok" if payload else "empty", database._jsonb(payload)))
                cursor.execute("DELETE FROM hok.battle_analysis_queue WHERE game_seq = %s", (job["game_seq"],))
            cursor.execute("""UPDATE hok.battle_analysis_pacing SET busy_count = %s, paused_code = %s
                WHERE active_snapshot_date = %s""", (busy_count, paused_code, job["snapshot_date"]))
            # An overrun must not trigger a catch-up request in its finishing slot.
            cursor.execute(_NEXT_SLOT)

        yield job, finish

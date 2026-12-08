"""One immutable raw Camp report per match, protected across archive workers."""

from contextlib import contextmanager
from importlib.resources import files

from glorybond.storage import database


def ensure_schema():
    database.execute_schema(files("glorybond.storage").joinpath("sql/battle_analysis.sql").read_text())


@contextmanager
def pending_analysis(game_seq):
    """Yield a private writer only for an unarchived, unlocked match.

    Keep the transaction lock until the single request and save finish. An error
    rolls back without recording a successful response; closing the connection
    releases the lock. Hash collisions merely skip a concurrently busy match.
    """
    with database._connect() as connection, connection.cursor() as cursor:
        cursor.execute("""SELECT pg_try_advisory_xact_lock(
            hashtext('glorybond.battle_analysis'), hashtext(%s)) AS acquired""", (str(game_seq),))
        if not cursor.fetchone()["acquired"]:
            yield None
            return
        cursor.execute("SELECT 1 FROM hok.battle_analyses WHERE game_seq = %s", (game_seq,))
        if cursor.fetchone() is not None:
            yield None
            return

        def save(payload, *, snapshot_date, player_id, game_server_id, relay_server_id):
            if not isinstance(payload, (dict, list)):
                raise ValueError("营地回顾响应须为 JSON 对象或数组")
            cursor.execute("""INSERT INTO hok.battle_analyses
                (game_seq, snapshot_date, player_id, game_server_id, relay_server_id, status, payload)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (game_seq) DO NOTHING""",
                (game_seq, snapshot_date, str(player_id), str(game_server_id), str(relay_server_id),
                 "ok" if payload else "empty", database._jsonb(payload)))
            return cursor.rowcount == 1

        yield save

"""Immutable daily Steam observations in the shared PostgreSQL store."""

from importlib.resources import files

from glorybond.storage import database


def ensure_schema():
    database.execute_schema(files("glorybond.storage").joinpath("sql/steam_playtime.sql").read_text())


def read_snapshots(steam_id, start_date, end_date):
    from psycopg.errors import UndefinedTable

    try:
        with database._connect() as connection, connection.cursor() as cursor:
            cursor.execute("""SELECT snapshot_date, observed_at, status, games
                FROM hok.steam_playtime_snapshots
                WHERE steam_id = %s AND snapshot_date BETWEEN %s AND %s
                ORDER BY snapshot_date""", (str(steam_id), start_date, end_date))
            return cursor.fetchall()
    except UndefinedTable:
        # Before the first archive batch the collector has not created its table.
        return []


def save_snapshot(steam_id, snapshot_date, observed_at, games, *, status="ok"):
    with database._connect() as connection, connection.cursor() as cursor:
        cursor.execute("""INSERT INTO hok.steam_playtime_snapshots
            (steam_id, snapshot_date, observed_at, status, games) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (steam_id, snapshot_date) DO NOTHING""",
            (str(steam_id), snapshot_date, observed_at, status, database._jsonb(games)))
        return cursor.rowcount == 1

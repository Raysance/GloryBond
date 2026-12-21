"""Write-side maintenance for the private, rebuildable group search index."""
import logging
from pathlib import Path

from glorybond.agent.tools.memory import history_index_terms

SQL_DIR = Path(__file__).with_name("sql")


def index_upserts(connection, rows):
    """Called in the archive transaction. The trigger already invalidated old tokens."""
    try:
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("SELECT to_regclass('hok.chat_search_documents') IS NOT NULL AS installed")
            if not cur.fetchone()["installed"]:
                return
            cur.executemany(
                """UPDATE hok.chat_search_documents SET terms=%s::text[]
                   WHERE message_order=(SELECT message_order FROM hok.group_chat_messages
                                        WHERE group_id=%s AND message_id=%s)
                     AND terms IS NULL""",
                ((history_index_terms(text), group, message) for group, message, text in rows),
            )
    except Exception as exc:
        # Roll back only the token write. Search includes dirty rows from the scoped view.
        logging.getLogger(__name__).warning("CHAT_INDEX_PENDING error_type=%s", type(exc).__name__)


def install(connection):
    with connection.transaction():
        connection.execute("SET LOCAL lock_timeout='1500ms'")
        connection.execute((SQL_DIR / "chat_search.sql").read_text())


def populate(connection, *, batch_size=512, rebuild=False, progress=None):
    """Lock only one ordered page per transaction, so a concurrent edit always wins."""
    if not 1 <= batch_size <= 2000:
        raise ValueError("batch_size must be 1..2000")
    seen = written = 0
    # Skip complete pages on a resumed build. Never hold archive locks during
    # jieba's one-time dictionary load.
    history_index_terms("初始化")
    last = None
    if not rebuild:
        with connection.transaction():
            first = connection.execute(
                """SELECT min(m.message_order) AS first FROM hok.group_chat_messages m
                   LEFT JOIN hok.chat_search_documents d USING(message_order)
                   WHERE d.terms IS NULL"""
            ).fetchone()["first"]
            if first is not None:
                last = first - 1
    while rebuild or last is not None:
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1500ms'")
            cur.execute(
                """WITH page AS MATERIALIZED (
                       SELECT message_order, group_id, message_id, source_timestamp, message_text
                       FROM hok.group_chat_messages
                       WHERE (%s::bigint IS NULL OR message_order > %s::bigint)
                       ORDER BY message_order LIMIT %s FOR NO KEY UPDATE
                   )
                   SELECT p.*, (%s OR d.terms IS NULL) AS needs_update FROM page p
                   LEFT JOIN hok.chat_search_documents d USING(message_order)
                   ORDER BY p.message_order""",
                (last, last, batch_size, rebuild), prepare=False,
            )
            page = cur.fetchall()
            if not page:
                break
            cur.executemany(
                """INSERT INTO hok.chat_search_documents
                       (message_order,group_id,message_id,source_timestamp,terms)
                   VALUES (%s,%s,%s,%s,%s::text[])
                   ON CONFLICT(message_order) DO UPDATE SET terms=excluded.terms,
                       group_id=excluded.group_id,message_id=excluded.message_id,
                       source_timestamp=excluded.source_timestamp""",
                ((r["message_order"], r["group_id"], r["message_id"], r["source_timestamp"],
                  history_index_terms(r["message_text"])) for r in page if r["needs_update"]),
            )
            written += sum(r["needs_update"] for r in page)
            seen += len(page)
            last = page[-1]["message_order"]
        if progress:
            progress(seen, written)
    with connection.transaction():
        connection.execute("SET LOCAL lock_timeout='1500ms'")
        if connection.execute(
            """SELECT 1 FROM hok.group_chat_messages m LEFT JOIN hok.chat_search_documents d
               USING(message_order) WHERE d.message_order IS NULL LIMIT 1"""
        ).fetchone():
            raise RuntimeError("Index coverage incomplete, rerun backfill")
        connection.execute("ANALYZE hok.chat_search_documents")
        connection.execute((SQL_DIR / "chat_search_views.sql").read_text())
    return seen, written

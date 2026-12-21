"""Ranking parity, safe incremental maintenance and scoped worker reads."""
import random
import unittest
from unittest.mock import MagicMock, patch

from glorybond.agent import remote_worker as worker
from glorybond.agent.tools import memory
from glorybond.storage import chat_search


class RankingTests(unittest.TestCase):
    def test_index_matches_original_bm25_rrf_including_dirty_and_zero_token_rows(self):
        rng = random.Random(867)
        words = ["排位", "王者荣耀", "Steam", "比赛", "今晚", "记录", "雪", "无关"]
        rows = [{"text": " ".join(rng.choices(words, k=1 + i % 7)), "id": i}
                for i in range(120)]
        rows.extend([{"text": "!!!", "id": 120}, {"text": "x" * 5000, "id": 121}])
        index = [memory.history_index_terms(row["text"]) for row in rows]
        self.assertLess(len(index[-1][0]), 128)
        for queries in (["Steam", "比赛"], ["今晚排位记录", "今晚", "排位"],
                        ["不存在qwz"], ["x" * 5000], [], ["雪"]):
            tokens = [memory.history_index_terms(q) for q in queries]
            requested = set().union(*tokens)
            for period in (1, 7, 999):
                with self.subTest(queries=len(queries), period=period):
                    hits, length = [], 0
                    for i, (row, terms) in enumerate(zip(rows, index)):
                        pending = (i + 1) % period == 0
                        if not pending:
                            length += len(terms)
                        if pending or requested.intersection(terms):
                            hits.append({"message_order": i, "terms": None if pending else terms,
                                         "pending_text": row["text"] if pending else None})
                    expected = memory.search_history_records(rows, queries)
                    actual = memory.rank_history_candidates(queries, tokens, iter(hits), len(rows), length)
                    self.assertEqual(actual, [(row["id"], row["score"], row["matches"]) for row in expected])

    def test_equal_scores_prefer_latest_candidate_and_preserve_query_order(self):
        rows = [{"message_order": key, "terms": ["game"]} for key in (90, 10)]
        ranked = memory.rank_history_candidates(["Game"], [["game"]], rows, 2, 2)
        self.assertEqual([x[0] for x in ranked], [10, 90])
        self.assertEqual(ranked[0][2], [{"query": "Game", "bm25": 0.1823}])


class ReadPathTests(unittest.TestCase):
    def test_scoped_candidate_stream_and_top_body_lookup(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cur = connection.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect = [{"ready": True}, {"n": 500, "total": 700}]
        cur.__iter__.side_effect = [
            iter([{"message_order": 1, "terms": None, "pending_text": "rank"},
                  {"message_order": 2, "terms": ["rank"]}]),
            iter([{"message_order": 1, "message_id": "x"}, {"message_order": 2, "message_id": "y"}]),
        ]
        args = {"principal": {"group_id": "200"}, "original_query": "rank",
                "queries": ["rank", "  rank  "], "before_timestamp": 900, "exclude_message_id": "42"}
        with patch.dict(worker.CONTEXT, memory=vars(memory)), \
             patch.object(worker, "db_connection", return_value=connection) as connect, \
             patch.object(memory, "search_history_records", side_effect=AssertionError("full scan")):
            result = worker.search_history(args)
        connect.assert_called_once_with("200")
        self.assertEqual(result["archive_messages"], 500)
        self.assertEqual([m["message_id"] for m in result["messages"]], ["y", "x"])
        self.assertEqual(len(result["messages"][0]["matches"]), 1)
        statements = [call.args for call in cur.execute.call_args_list if " FROM hok.chat_search_" in call.args[0]]
        self.assertEqual(len(statements), 3)
        for sql, params in statements:
            self.assertIn("d.source_timestamp<=%s", sql)
            self.assertIn("d.message_id<>%s", sql)
            self.assertEqual(list(params[-3:]), ["200", 900, "42"])
        self.assertIn("hok.chat_history_messages", statements[-1][0])
        self.assertNotIn("hok.group_chat_messages", str(cur.execute.call_args_list))
        cur.fetchall.assert_not_called()

    def test_unpublished_views_use_original_scoped_reader(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cur = connection.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = {"ready": False}
        cur.fetchall.return_value = [{"text": "red", "message_id": "42"}]
        with patch.dict(worker.CONTEXT, memory=vars(memory)), \
             patch.object(worker, "db_connection", return_value=connection):
            result = worker.search_history({"principal": {"all_groups": True, "scopes": ["chat.cross_group"]},
                                            "original_query": "red", "exclude_message_id": "42"})
        self.assertEqual(result["messages"][0]["message_id"], "42")
        self.assertNotIn("message_id<>", cur.execute.call_args.args[0])


class MaintenanceTests(unittest.TestCase):
    def test_index_failure_isolated_in_savepoint(self):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = {"installed": True}
        cur.executemany.side_effect = ValueError("private")
        with self.assertLogs(chat_search.__name__, level="WARNING") as log:
            chat_search.index_upserts(conn, [("1", "2", "text")])
        self.assertNotIn("private", log.output[0])
        self.assertIs(conn.transaction.return_value.__exit__.call_args.args[0], ValueError)

    def test_bulk_tokens_are_bound_by_group_and_message(self):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = {"installed": True}
        chat_search.index_upserts(conn, [("1", "2", "red RED"), ("3", "2", "blue")])
        self.assertEqual(list(cur.executemany.call_args.args[1]), [(["red"], "1", "2"), (["blue"], "3", "2")])

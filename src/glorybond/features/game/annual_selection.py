"""Keep a bounded set of previously selected games, never a saved executable query."""

from dataclasses import dataclass

from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError


@dataclass(frozen=True, slots=True)
class Sample:
    marker: tuple
    included: bytes

    @classmethod
    def capture(cls, snapshot, rows, ids):
        # The private projection assigns dense local indices, starting at one.
        # One byte per game keeps the entire cache bounded even for large reports.
        included = bytearray(len(snapshot.rows) + 1)
        for game, *_ in rows:
            if game[0] in ids:
                included[game[0]] = 1
        return cls(snapshot.marker, bytes(included))

    def narrow(self, snapshot, rows):
        if snapshot.marker != self.marker:
            return []
        return [row for row in rows if self.included[row[0][0]]]


def selection_sql(sql):
    """For a simple filtered source, enumerate the games represented by its rows.

    Do not reinterpret a ranking, a conditional aggregate or a multi-source result
    as one cohort. The caller still uses the same read-only SQLite authorizer.
    """
    try:
        tree = parse_one(sql, read="sqlite")
        if not isinstance(tree, exp.Select) or not tree.args.get("where"):
            return None
        if any(
            tree.args.get(key)
            for key in (
                "with_",
                "group",
                "having",
                "joins",
                "qualify",
                "limit",
                "offset",
                "distinct",
                "windows",
            )
        ):
            return None
        if tree.find(
            exp.Subquery, exp.Exists, exp.Window, exp.Case, exp.Filter, exp.If
        ):
            return None
        source = tree.args.get("from_")
        if not source or not isinstance(source.this, exp.Table):
            return None
        if len(list(tree.find_all(exp.Table))) != 1:
            return None
        if source.this.name.lower() not in {"games", "mates", "players", "power"}:
            return None
        # Preserve the source alias and predicate, but not the model's projection.
        return (
            exp.select("id")
            .distinct()
            .from_(source.this.copy())
            .where(tree.args["where"].this.copy())
            .sql(dialect="sqlite", comments=False)
        )
    except (SqlglotError, ValueError, RecursionError, TypeError, IndexError):
        return None

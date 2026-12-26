"""PostgreSQL bitemporal ledger. Same public methods as temporal/memory_ledger.MemoryLedger.

Each write runs in one transaction. A correction locks the target row, inserts the new version,
and closes the target's transaction-time interval. The trigger in schema.sql permits only that
closure, so history cannot be rewritten even by a direct SQL session.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from psycopg.errors import IntegrityError

from app.temporal import rules
from app.temporal.model import FactRow, chain_for

_COLUMNS = (
    "fact_id, subject_id, predicate, object_id, value, valid_from, valid_to, recorded_from, recorded_to, "
    "source_id, source_version, status, supersedes_fact_id, access_scope, tenant_id"
)


def _row(data: dict[str, Any]) -> FactRow:
    return FactRow(**{k: data[k] for k in FactRow.__dataclass_fields__})


class PgLedger:
    def __init__(self, pool):
        self.pool = pool

    # ----- writes -----
    def assert_fact(self, fact: dict[str, Any], *, recorded_at: datetime, actor: str = "system",
                    fact_id: str | None = None) -> FactRow:
        rules.validate_new_fact(fact)
        new_id = fact_id or f"F-{uuid4().hex[:12]}"
        with self.pool.connection() as conn, conn.transaction():
            try:
                conn.execute(
                    """INSERT INTO temporal_facts (fact_id, subject_id, predicate, object_id, value, valid_from,
                       valid_to, recorded_from, recorded_to, source_id, source_version, status, supersedes_fact_id,
                       access_scope, tenant_id)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NULL,%s,%s,'asserted',NULL,%s,%s)""",
                    (new_id, fact["subject_id"], fact["predicate"], fact["object_id"], fact.get("value"),
                     fact["valid_from"], fact.get("valid_to"), recorded_at, fact["source_id"],
                     fact.get("source_version", 1), fact["access_scope"], fact.get("tenant_id", "health-plan-main")),
                )
            except IntegrityError as exc:
                raise rules.LedgerError(f"could not record fact: {exc.diag.message_primary}", "DB_CONSTRAINT") from exc
            self._event(conn, new_id, "asserted", actor, recorded_at)
        return self.get(new_id)

    def correct_fact(self, target_id: str, changes: dict[str, Any], *, recorded_at: datetime,
                     actor: str = "system", fact_id: str | None = None, reason: str | None = None) -> FactRow:
        new_id = fact_id or f"F-{uuid4().hex[:12]}"
        with self.pool.connection() as conn, conn.transaction():
            target = self._locked(conn, target_id)
            rules.check_supersedable(target, recorded_at)
            new_row = rules.build_correction(target, changes, recorded_at, new_id)
            self._insert_version(conn, new_row)
            self._close(conn, target_id, recorded_at)
            self._event(conn, new_id, "corrected", actor, recorded_at, target_id, reason)
        return new_row

    def retract_fact(self, target_id: str, *, recorded_at: datetime, reason: str,
                     actor: str = "system", fact_id: str | None = None) -> FactRow:
        new_id = fact_id or f"F-{uuid4().hex[:12]}"
        with self.pool.connection() as conn, conn.transaction():
            target = self._locked(conn, target_id)
            rules.check_supersedable(target, recorded_at)
            new_row = rules.build_retraction(target, recorded_at, new_id)
            self._insert_version(conn, new_row)
            self._close(conn, target_id, recorded_at)
            self._event(conn, new_id, "retracted", actor, recorded_at, target_id, reason)
        return new_row

    def _locked(self, conn, fact_id: str) -> FactRow | None:
        data = conn.execute(f"SELECT {_COLUMNS} FROM temporal_facts WHERE fact_id = %s FOR UPDATE", (fact_id,)).fetchone()
        return _row(data) if data else None

    def _insert_version(self, conn, row: FactRow) -> None:
        conn.execute(
            f"""INSERT INTO temporal_facts ({_COLUMNS}) VALUES
                (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (row.fact_id, row.subject_id, row.predicate, row.object_id, row.value, row.valid_from, row.valid_to,
             row.recorded_from, row.recorded_to, row.source_id, row.source_version, row.status,
             row.supersedes_fact_id, row.access_scope, row.tenant_id),
        )

    def _close(self, conn, fact_id: str, at: datetime) -> None:
        conn.execute("UPDATE temporal_facts SET recorded_to = %s WHERE fact_id = %s AND recorded_to IS NULL",
                     (at, fact_id))

    def _event(self, conn, fact_id, action, actor, at, related=None, reason=None) -> None:
        conn.execute(
            """INSERT INTO fact_events (fact_id, action, related_fact_id, actor, reason, recorded_at)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (fact_id, action, related, actor, reason, at),
        )

    # ----- reads -----
    def get(self, fact_id: str) -> FactRow | None:
        with self.pool.connection() as conn:
            data = conn.execute(f"SELECT {_COLUMNS} FROM temporal_facts WHERE fact_id = %s", (fact_id,)).fetchone()
        return _row(data) if data else None

    def _select(self, where: str, params: tuple) -> list[FactRow]:
        with self.pool.connection() as conn:
            rows = conn.execute(f"SELECT {_COLUMNS} FROM temporal_facts WHERE {where} ORDER BY recorded_from, fact_id",
                                params).fetchall()
        return [_row(r) for r in rows]

    def fetch_out(self, subject_id: str, predicate: str) -> list[FactRow]:
        return self._select("subject_id = %s AND predicate = %s", (subject_id, predicate))

    def fetch_in(self, object_id: str, predicate: str) -> list[FactRow]:
        return self._select("object_id = %s AND predicate = %s", (object_id, predicate))

    def fetch_subject(self, subject_id: str) -> list[FactRow]:
        return self._select("subject_id = %s", (subject_id,))

    def fetch_believed(self, known_as_of: datetime) -> list[FactRow]:
        return self._select("recorded_from <= %s AND (recorded_to IS NULL OR recorded_to > %s)",
                            (known_as_of, known_as_of))

    def history(self, fact_id: str) -> list[FactRow]:
        row = self.get(fact_id)
        if row is None:
            return []
        siblings = self._select("subject_id = %s AND predicate = %s", (row.subject_id, row.predicate))
        return chain_for(siblings, fact_id)

    def events(self, fact_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.pool.connection() as conn:
            if fact_id:
                rows = conn.execute("SELECT * FROM fact_events WHERE fact_id = %s OR related_fact_id = %s "
                                    "ORDER BY event_id DESC LIMIT %s", (fact_id, fact_id, limit)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM fact_events ORDER BY event_id DESC LIMIT %s", (limit,)).fetchall()
        for row in rows:
            row["recorded_at"] = row["recorded_at"].isoformat()
        return rows

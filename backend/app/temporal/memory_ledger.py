"""In-memory bitemporal ledger. Same operations and rules as the PostgreSQL ledger.

Used by unit tests and by the offline workflow tests. The append-only behaviour is emulated:
rows are replaced only to close their transaction-time interval, exactly once.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any

from app.temporal import rules
from app.temporal.model import FactRow, chain_for


class MemoryLedger:
    def __init__(self) -> None:
        self._facts: dict[str, FactRow] = {}
        self._order: list[str] = []
        self._events: list[dict[str, Any]] = []
        self._seq = 0

    # ----- writes -----
    def _next_id(self) -> str:
        self._seq += 1
        return f"F-{self._seq:05d}"

    def _store(self, row: FactRow) -> None:
        if row.fact_id in self._facts:
            raise rules.LedgerError(f"duplicate fact_id {row.fact_id}", "DUPLICATE")
        self._facts[row.fact_id] = row
        self._order.append(row.fact_id)

    def _event(self, fact_id: str, action: str, actor: str, recorded_at: datetime,
               related: str | None = None, reason: str | None = None) -> None:
        self._events.append({"fact_id": fact_id, "action": action, "actor": actor,
                             "recorded_at": recorded_at, "related_fact_id": related, "reason": reason})

    def assert_fact(self, fact: dict[str, Any], *, recorded_at: datetime, actor: str = "system",
                    fact_id: str | None = None) -> FactRow:
        rules.validate_new_fact(fact)
        row = FactRow(
            fact_id=fact_id or self._next_id(),
            subject_id=fact["subject_id"],
            predicate=fact["predicate"],
            object_id=fact["object_id"],
            value=fact.get("value"),
            valid_from=fact["valid_from"],
            valid_to=fact.get("valid_to"),
            recorded_from=recorded_at,
            recorded_to=None,
            source_id=fact["source_id"],
            source_version=fact.get("source_version", 1),
            status="asserted",
            supersedes_fact_id=None,
            access_scope=fact["access_scope"],
            tenant_id=fact.get("tenant_id", "health-plan-main"),
        )
        self._store(row)
        self._event(row.fact_id, "asserted", actor, recorded_at)
        return row

    def correct_fact(self, target_id: str, changes: dict[str, Any], *, recorded_at: datetime,
                     actor: str = "system", fact_id: str | None = None, reason: str | None = None) -> FactRow:
        target = rules.check_supersedable(self._facts.get(target_id), recorded_at)
        new_row = rules.build_correction(target, changes, recorded_at, fact_id or self._next_id())
        self._close(target, recorded_at)
        self._store(new_row)
        self._event(new_row.fact_id, "corrected", actor, recorded_at, target_id, reason)
        return new_row

    def retract_fact(self, target_id: str, *, recorded_at: datetime, reason: str,
                     actor: str = "system", fact_id: str | None = None) -> FactRow:
        target = rules.check_supersedable(self._facts.get(target_id), recorded_at)
        new_row = rules.build_retraction(target, recorded_at, fact_id or self._next_id())
        self._close(target, recorded_at)
        self._store(new_row)
        self._event(new_row.fact_id, "retracted", actor, recorded_at, target_id, reason)
        return new_row

    def _close(self, row: FactRow, at: datetime) -> None:
        # The PostgreSQL trigger allows exactly this change: recorded_to from NULL to a value.
        self._facts[row.fact_id] = replace(row, recorded_to=at)

    # ----- reads -----
    def get(self, fact_id: str) -> FactRow | None:
        return self._facts.get(fact_id)

    def fetch_out(self, subject_id: str, predicate: str) -> list[FactRow]:
        return [f for f in self._rows() if f.subject_id == subject_id and f.predicate == predicate]

    def fetch_in(self, object_id: str, predicate: str) -> list[FactRow]:
        return [f for f in self._rows() if f.object_id == object_id and f.predicate == predicate]

    def fetch_subject(self, subject_id: str) -> list[FactRow]:
        return [f for f in self._rows() if f.subject_id == subject_id]

    def fetch_believed(self, known_as_of: datetime) -> list[FactRow]:
        return [f for f in self._rows() if f.recorded_from <= known_as_of
                and (f.recorded_to is None or known_as_of < f.recorded_to)]

    def history(self, fact_id: str) -> list[FactRow]:
        row = self._facts.get(fact_id)
        if row is None:
            return []
        siblings = self.fetch_out(row.subject_id, row.predicate) + self.fetch_in(row.object_id, row.predicate)
        return chain_for(list({f.fact_id: f for f in siblings}.values()), fact_id)

    def events(self, fact_id: str | None = None, limit: int | None = None) -> list[dict[str, Any]]:
        out = [e for e in self._events if fact_id is None or fact_id in (e["fact_id"], e["related_fact_id"])]
        out = list(reversed(out))
        return out[:limit] if limit else out

    def _rows(self) -> list[FactRow]:
        return [self._facts[i] for i in self._order]


def as_date(value: str | date) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


def as_datetime(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

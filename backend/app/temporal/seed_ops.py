"""Replays the seed operation log (data/fixtures/ledger_seed.json) into any ledger with the same API.

Used by the PostgreSQL seeder at migration time and by the offline unit tests on MemoryLedger.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.temporal.memory_ledger import as_datetime


def _date(value: Any) -> date | None:
    return date.fromisoformat(value) if isinstance(value, str) and value else None


def replay(ledger, operations: list[dict[str, Any]]) -> int:
    for op in operations:
        at = as_datetime(op["recorded_at"])
        actor = op.get("actor", "seed-loader")
        if op["op"] == "assert":
            fact = dict(op["fact"])
            fact["valid_from"] = _date(fact["valid_from"])
            fact["valid_to"] = _date(fact.get("valid_to"))
            ledger.assert_fact(fact, recorded_at=at, actor=actor, fact_id=op["fact_id"])
        elif op["op"] == "correct":
            changes = {k: (_date(v) if k.startswith("valid_") else v) for k, v in op["changes"].items()}
            ledger.correct_fact(op["target"], changes, recorded_at=at, actor=actor,
                                fact_id=op["fact_id"], reason=op.get("reason"))
        elif op["op"] == "retract":
            ledger.retract_fact(op["target"], recorded_at=at, reason=op["reason"], actor=actor,
                                fact_id=op["fact_id"])
        else:
            raise ValueError(f"unknown seed operation {op['op']}")
    return len(operations)

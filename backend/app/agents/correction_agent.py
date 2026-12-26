"""Agent 9: correction workflow (control plane, data steward only).

Every write is a new ledger row. A correction moves valid time or changes the value and records why.
A retraction marks a fact as no longer in effect and links it to the fact it retracts. Conflict
resolution is a retraction of the side the steward rejects, with the reason recorded.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from uuid import uuid4

from app.security.access import Principal
from app.temporal import rules


def _new_id() -> str:
    return f"F-{uuid4().hex[:12]}"


def _typed_changes(changes: dict) -> dict:
    """JSON sends dates as strings. Convert valid-time fields before they reach the rules."""
    out = dict(changes)
    for key in ("valid_from", "valid_to"):
        if isinstance(out.get(key), str):
            out[key] = date.fromisoformat(out[key])
    return out


async def assert_fact(deps, principal: Principal, fact: dict, recorded_at: datetime) -> dict:
    row = await asyncio.to_thread(deps.ledger.assert_fact, fact, recorded_at=recorded_at, actor=principal.sub,
                                  fact_id=_new_id())
    return row.to_dict()


async def correct_fact(deps, principal: Principal, target_id: str, changes: dict, reason: str,
                       recorded_at: datetime) -> dict:
    if not reason.strip():
        raise rules.LedgerError("a reason is required for a correction", "REASON_REQUIRED")
    row = await asyncio.to_thread(deps.ledger.correct_fact, target_id, _typed_changes(changes), recorded_at=recorded_at,
                                  actor=principal.sub, fact_id=_new_id(), reason=reason)
    return row.to_dict()


async def retract_fact(deps, principal: Principal, target_id: str, reason: str, recorded_at: datetime) -> dict:
    if not reason.strip():
        raise rules.LedgerError("a reason is required for a retraction", "REASON_REQUIRED")
    row = await asyncio.to_thread(deps.ledger.retract_fact, target_id, recorded_at=recorded_at, reason=reason,
                                  actor=principal.sub, fact_id=_new_id())
    return row.to_dict()

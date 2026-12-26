"""Agent 4: conflict detection.

Finds overlapping contradictory facts for the member (functional predicates only) as the system
believed them at the known-as-of time and now. A conflict that overlaps the service date and touches
an edge on the answer path blocks the verdict, which becomes conflict_unresolved and is routed to a
data steward. The agent does not choose a winner.
"""

from __future__ import annotations

import asyncio

from app.temporal.conflicts import conflicts_touching, detect_conflicts, overlaps_at


def _visible_rows(ledger, member_id: str, principal):
    return [r for r in ledger.fetch_subject(member_id) if principal.can_read_fact(r)]


async def run(state: dict, deps) -> dict:
    if state.get("halt"):
        return {"conflicts": [], "blocking_conflicts": [], "blocking_current_conflicts": []}
    member_id = state["member_id"]
    principal = state["principal"]
    valid_at = state["valid_at"]

    def compute():
        known = detect_conflicts(_visible_rows(deps.ledger, member_id, principal),
                                 state["known_as_of"])
        now = detect_conflicts(_visible_rows(deps.ledger, member_id, principal),
                               state["evaluated_at"])
        return known, now

    known, now = await asyncio.to_thread(compute)
    path_ids = set()
    if state.get("as_known") is not None:
        for path in state["as_known"].paths:
            path_ids.update(r.fact_id for r in path)
    current_ids = set()
    if state.get("current") is not None:
        for path in state["current"].paths:
            current_ids.update(r.fact_id for r in path)
    blocking = [c for c in conflicts_touching(known, path_ids) if overlaps_at(c, valid_at)]
    blocking_now = [c for c in conflicts_touching(now, current_ids) if overlaps_at(c, valid_at)]
    return {"conflicts": known, "current_conflicts": now, "blocking_conflicts": blocking,
            "blocking_current_conflicts": blocking_now}

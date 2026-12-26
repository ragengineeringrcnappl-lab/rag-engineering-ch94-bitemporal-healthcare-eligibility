"""Agent 3: temporal graph traversal.

Runs the question's path specification twice:
* as known at known_as_of, for the answer the operator would have given then;
* as known now, for the current corrected interpretation.
Both runs apply the valid-time and transaction-time join tests. Rejected edges are kept with reasons.
The relational baseline (engine=relational) runs the same question as one SQL join for comparison.
"""

from __future__ import annotations

import asyncio

from app.temporal.graph import PATH_SPECS, traverse


def _targets(state: dict) -> dict[str, str]:
    targets = {}
    if state.get("provider_id"):
        targets["provider_id"] = state["provider_id"]
    if state.get("benefit_id"):
        targets["benefit_id"] = state["benefit_id"]
    return targets


async def run(state: dict, deps) -> dict:
    if state.get("halt"):
        return {}
    question_type = state["question_type"]
    member_id = state["member_id"]
    principal = state["principal"]
    valid_at = state["valid_at"]
    known_as_of = state["known_as_of"]
    now = state["evaluated_at"]
    targets = _targets(state)

    if state.get("engine") == "relational":
        if deps.relational is None:
            raise RuntimeError("relational baseline is not configured")
        as_known, current = await asyncio.to_thread(
            lambda: (deps.relational.match(question_type, member_id, targets, valid_at, known_as_of, principal),
                     deps.relational.match(question_type, member_id, targets, valid_at, now, principal)))
        return {"as_known": as_known, "current": current}

    spec = PATH_SPECS[question_type]

    def run_both():
        can_read = principal.can_read_fact
        as_known = traverse(deps.ledger, spec, start_member=member_id, targets=targets,
                            valid_at=valid_at, known_as_of=known_as_of, can_read=can_read)
        current = traverse(deps.ledger, spec, start_member=member_id, targets=targets,
                           valid_at=valid_at, known_as_of=now, can_read=can_read)
        return as_known, current

    as_known, current = await asyncio.to_thread(run_both)
    return {"as_known": as_known, "current": current}

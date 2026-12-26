"""Agent 8: audit. Writes one row for every question, allowed or denied.

The row stores the verdict, the temporal qualifiers and the member ID, and a SHA-256 of the question
text. The question text itself is not stored.
"""

from __future__ import annotations

import asyncio
import hashlib

from app.security.access import Principal


async def run(state: dict, deps) -> dict:
    principal: Principal | None = state.get("principal")
    digest = hashlib.sha256(state["question"].encode("utf-8")).hexdigest() if state.get("question") else None
    verdict = state.get("verdict")
    if verdict == "scope_denied":
        decision = "deny"
    elif verdict in {"ambiguous", "erased", "not_found"}:
        decision = "refuse"
    else:
        decision = "answer"
    await asyncio.to_thread(
        deps.repo.record_audit,
        request_id=state["request_id"],
        service="data-plane",
        principal_id=principal.sub if principal else None,
        action="temporal_query",
        decision=decision,
        verdict=state.get("verdict"),
        member_id=state.get("member_id"),
        valid_at=state.get("valid_at"),
        known_as_of=state.get("known_as_of"),
        question_sha256=digest,
        detail={
            "question_type": state.get("question_type"),
            "engine": state.get("engine"),
            "current_verdict": state.get("current_verdict"),
            "evidence_count": len(state.get("evidence", [])),
            "rejected_count": len(state.get("rejected", [])),
            "documents_cited": len(state.get("citations", [])),
            "identity": state.get("identity"),
        },
    )
    return {"audited": True}

"""Agent 2: access scope gate.

Checks the caller's role for the query action and the caller's member scope before any graph
or document read. A denial halts the workflow and returns no evidence, and the reply does not say
whether the member exists beyond what the caller already supplied.
"""

from __future__ import annotations

from app.security.access import Principal


async def run(state: dict, deps) -> dict:
    principal: Principal = state["principal"]
    if not principal.has_role_for("query"):
        return {"halt": True, "verdict": "scope_denied", "scope_ok": False,
                "answer": "Your role is not permitted to ask coverage questions."}
    member_id = state.get("member_id")
    if member_id is None or not principal.can_read_member(member_id):
        return {"halt": True, "verdict": "scope_denied", "scope_ok": False,
                "answer": "This member is outside your access scope. The question was not answered."}
    provider_id = state.get("provider_id")
    if state.get("question_type") == "in_network" and provider_id is None:
        return {"halt": True, "verdict": "not_found", "scope_ok": True,
                "answer": "A provider reference is required for an in-network question."}
    return {"halt": False, "scope_ok": True}

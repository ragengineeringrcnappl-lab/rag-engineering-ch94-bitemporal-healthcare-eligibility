"""Agent 6: answer composition.

Builds the verdict as known at the operator's time and the current corrected verdict, then writes an
answer that states both temporal qualifiers (valid time = service date, transaction time = as-known
date). Benefit-rule excerpts from retrieved documents are added through the answerer, with [n] citations.
"""

from __future__ import annotations

import asyncio

from app.llm.budget import fit_context
from app.workflows.verdicts import QUESTION_LABEL, decide

HUMAN = {
    "in_network": {"in_network": "yes, in network", "not_in_network": "no, not in network",
                   "conflict_unresolved": "unresolved: conflicting records overlap the service date"},
    "benefit_coverage": {"covered": "yes, covered", "not_covered": "no, not covered",
                         "conflict_unresolved": "unresolved: conflicting records overlap the service date"},
    "authorization": {"authorized": "yes, authorized", "not_authorized": "no, not authorized",
                      "conflict_unresolved": "unresolved: conflicting records overlap the service date"},
}


async def run(state: dict, deps) -> dict:
    if state.get("halt"):
        return {"verdict": state["verdict"], "answer": state.get("answer", ""),
                "current_verdict": state["verdict"], "citations": []}

    qtype = state["question_type"]
    as_known = state["as_known"]
    current = state["current"]
    blocking_known = state.get("blocking_conflicts", [])
    blocking_now = state.get("blocking_current_conflicts", [])
    verdict = decide(qtype, as_known, blocking_known)
    current_verdict = decide(qtype, current, blocking_now)

    label = QUESTION_LABEL[qtype]
    provider = f" {state['provider_id']}" if state.get("provider_id") else ""
    benefit = f" {state['benefit_id']}" if state.get("benefit_id") else ""
    qualifiers = (f"valid time {state['valid_at'].isoformat()}, "
                  f"transaction time as known on {state['known_as_of'].date().isoformat()}")
    text = (f"{label}{provider or benefit} on {state['valid_at'].isoformat()}? "
            f"As known on {state['known_as_of'].date().isoformat()}: {HUMAN[qtype][verdict]}. ")
    if current_verdict != verdict:
        text += (f"Current corrected view (as known {state['evaluated_at'].date().isoformat()}): "
                 f"{HUMAN[qtype][current_verdict]}. The difference comes from a later correction or retraction, "
                 f"and the earlier answer is kept for audit.")
    else:
        text += "The current corrected view gives the same answer."
    text += f" Qualifiers: {qualifiers}."

    passages = fit_context(state.get("passages", []), 600)
    citations = []
    if passages:
        excerpt = await deps.answerer.answer(state["question"], passages, 80)
        if excerpt:
            text += f" Benefit rule excerpt: {excerpt}"
        citations = [{"doc_id": p["doc_id"], "title": p["title"], "version": p["version"],
                      "access_scope": p["access_scope"], "score": round(p["score"], 4)} for p in passages]
    return {"verdict": verdict, "current_verdict": current_verdict, "answer": text,
            "citations": citations, "qualifiers": qualifiers, "model_id": deps.answerer.model_id}

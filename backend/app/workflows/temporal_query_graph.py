"""LangGraph workflow for one temporal coverage question:

    identity -> access_scope -> temporal_graph -> conflicts -> retrieval -> answer -> provenance -> audit

A halt (ambiguous identity, erased member, scope denial, unknown reference) skips the middle steps and
goes straight to answer, provenance and audit, so every question leaves an audit row.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from app.agents import (
    access_scope_agent,
    answer_agent,
    audit_agent,
    conflict_agent,
    identity_agent,
    provenance_agent,
    retrieval_agent,
    temporal_graph_agent,
)
from app.runtime import Deps


class TemporalState(TypedDict, total=False):
    request_id: str
    principal: Any
    question: str
    question_type: str
    member_ref: str
    provider_ref: str | None
    benefit_ref: str | None
    valid_at: date
    known_as_of: datetime
    evaluated_at: datetime
    engine: str
    member_id: str | None
    provider_id: str | None
    benefit_id: str | None
    member_label: str
    identity: dict
    scope_ok: bool
    halt: bool
    as_known: Any
    current: Any
    conflicts: list
    current_conflicts: list
    blocking_conflicts: list
    blocking_current_conflicts: list
    passages: list
    verdict: str
    current_verdict: str
    answer: str
    qualifiers: str
    citations: list
    model_id: str
    evidence: list
    path: list
    rejected: list
    timeline: list
    graph: dict
    conflicts_touching_answer: list
    audited: bool


def _after(next_node: str):
    def route(state: TemporalState) -> str:
        return "answer" if state.get("halt") else next_node

    return route


def build_temporal_query_graph(deps: Deps):
    async def identity(state: TemporalState) -> dict:
        return await identity_agent.run(state, deps)

    async def access_scope(state: TemporalState) -> dict:
        return await access_scope_agent.run(state, deps)

    async def temporal_graph(state: TemporalState) -> dict:
        return await temporal_graph_agent.run(state, deps)

    async def conflicts(state: TemporalState) -> dict:
        return await conflict_agent.run(state, deps)

    async def retrieval(state: TemporalState) -> dict:
        return await retrieval_agent.run(state, deps)

    async def answer(state: TemporalState) -> dict:
        return await answer_agent.run(state, deps)

    async def provenance(state: TemporalState) -> dict:
        if not state.get("halt") and state.get("member_id"):
            label = await _label(deps, state["member_id"])
            return await provenance_agent.run({**state, "member_label": label}, deps)
        return await provenance_agent.run(state, deps)

    async def audit(state: TemporalState) -> dict:
        return await audit_agent.run(state, deps)

    graph = StateGraph(TemporalState)
    graph.add_node("identity", identity)
    graph.add_node("access_scope", access_scope)
    graph.add_node("temporal_graph", temporal_graph)
    graph.add_node("conflicts", conflicts)
    graph.add_node("retrieval", retrieval)
    graph.add_node("answer", answer)
    graph.add_node("provenance", provenance)
    graph.add_node("audit", audit)

    graph.set_entry_point("identity")
    graph.add_conditional_edges("identity", _after("access_scope"))
    graph.add_conditional_edges("access_scope", _after("temporal_graph"))
    graph.add_conditional_edges("temporal_graph", _after("conflicts"))
    graph.add_conditional_edges("conflicts", _after("retrieval"))
    graph.add_conditional_edges("retrieval", _after("answer"))
    graph.add_edge("answer", "provenance")
    graph.add_edge("provenance", "audit")
    graph.add_edge("audit", END)
    return graph.compile()


async def _label(deps: Deps, member_id: str) -> str:
    import asyncio

    entity = await asyncio.to_thread(deps.repo.entity, member_id)
    return entity["display_name"] if entity else member_id

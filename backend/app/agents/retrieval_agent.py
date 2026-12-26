"""Agent 5: document retrieval (RAG) over benefit and network documents.

Only documents whose effective window contains the service date are searched, and only those whose
access scope the caller can read. Member notices are included only for a member the caller may read.
"""

from __future__ import annotations

import asyncio


async def run(state: dict, deps) -> dict:
    if state.get("halt"):
        return {"passages": []}
    principal = state["principal"]
    member_id = state["member_id"]
    scopes = [s for s in ("benefit-public", "network", f"member:{member_id}") if principal.can_read_scope(s)]
    question = f"{state['question_type'].replace('_', ' ')} rules for the service date {state['valid_at'].isoformat()}"
    vector = await asyncio.to_thread(deps.embedder.embed_query, question)
    passages = await asyncio.to_thread(deps.repo.search_chunks, vector, scopes, state["valid_at"], 4)
    return {"passages": passages}

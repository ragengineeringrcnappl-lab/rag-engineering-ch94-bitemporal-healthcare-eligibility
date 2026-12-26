"""Agent 1: identity resolution.

Accepts either a canonical ID (M-1001, PRV-101) or a source reference (SOURCE:ALIAS, for example
EDI-834:EDI-A-7781). A reference that matches more than one record is surfaced as "ambiguous" with
the candidate IDs. The agent never picks one of them.
"""

from __future__ import annotations

import asyncio

def _resolve(ref: str, expected_type: str, deps) -> tuple[str, list[dict]]:
    """Returns (status, candidates). status is resolved, not_found, ambiguous or erased."""
    if ":" in ref:
        source, alias = ref.split(":", 1)
        matches = [m for m in deps.repo.resolve_alias(source.strip(), alias.strip())
                   if m["entity_type"] == expected_type]
    else:
        entity = deps.repo.entity(ref.strip())
        matches = [entity] if entity and entity["entity_type"] == expected_type else []
    if not matches:
        return "not_found", []
    if len(matches) > 1:
        return "ambiguous", [{"entity_id": m["entity_id"], "entity_type": m["entity_type"]} for m in matches]
    if matches[0]["status"] == "erased":
        return "erased", [{"entity_id": matches[0]["entity_id"], "entity_type": matches[0]["entity_type"]}]
    return "resolved", [{"entity_id": matches[0]["entity_id"], "entity_type": matches[0]["entity_type"]}]


async def run(state: dict, deps) -> dict:
    def resolve_all() -> dict:
        out: dict = {"identity": {}}
        member_status, member_candidates = _resolve(state["member_ref"], "member", deps)
        out["identity"]["member"] = {"status": member_status, "candidates": member_candidates}
        if member_status == "resolved":
            out["member_id"] = member_candidates[0]["entity_id"]

        if state.get("provider_ref"):
            status, cands = _resolve(state["provider_ref"], "provider", deps)
            out["identity"]["provider"] = {"status": status, "candidates": cands}
            if status == "resolved":
                out["provider_id"] = cands[0]["entity_id"]

        if state.get("benefit_ref"):
            status, cands = _resolve(state["benefit_ref"], "benefit", deps)
            out["identity"]["benefit"] = {"status": status, "candidates": cands}
            if status == "resolved":
                out["benefit_id"] = cands[0]["entity_id"]
        return out

    result = await asyncio.to_thread(resolve_all)
    statuses = {v["status"] for v in result["identity"].values()}

    if "ambiguous" in statuses:
        result.update(halt=True, verdict="ambiguous",
                      answer="The reference matches more than one record. The system does not guess. "
                             "A data steward must confirm the identifier before this question can be answered.")
    elif "erased" in statuses:
        result.update(halt=True, verdict="erased",
                      answer="This member's identifiers were erased under a governed erasure request. "
                             "Only pseudonymous coverage history remains and it cannot be linked to a name.")
    elif "not_found" in statuses:
        result.update(halt=True, verdict="not_found", answer="No record matches that reference.")
    else:
        result["halt"] = False
    return result

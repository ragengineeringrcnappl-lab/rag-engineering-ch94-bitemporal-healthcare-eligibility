"""Agent 7: provenance and explanation.

Turns the traversal into evidence the auditor can check: every edge with its source, source version,
valid-time and transaction-time intervals and status, the rejected edges with reasons, the version
timeline of each edge, and a small graph (nodes and edges) for the UI.
"""

from __future__ import annotations

import asyncio

from app.temporal.model import FactRow


def _evidence(row: FactRow) -> dict:
    return {
        "fact_id": row.fact_id,
        "predicate": row.predicate,
        "subject_id": row.subject_id,
        "object_id": row.object_id,
        "value": row.value,
        "source_id": row.source_id,
        "source_version": row.source_version,
        "valid_from": row.valid_from.isoformat(),
        "valid_to": row.valid_to.isoformat() if row.valid_to else None,
        "recorded_from": row.recorded_from.isoformat(),
        "recorded_to": row.recorded_to.isoformat() if row.recorded_to else None,
        "status": row.status,
        "supersedes_fact_id": row.supersedes_fact_id,
    }


def _timeline(ledger, rows: list[FactRow]) -> list[dict]:
    seen: dict[str, dict] = {}
    for row in rows:
        for version in ledger.history(row.fact_id):
            seen[version.fact_id] = _evidence(version)
    return sorted(seen.values(), key=lambda e: (e["recorded_from"], e["fact_id"]))


async def run(state: dict, deps) -> dict:
    if state.get("halt") or state.get("as_known") is None:
        return {"evidence": [], "rejected": [], "timeline": [], "graph": {"nodes": [], "edges": []},
                "path": []}
    as_known = state["as_known"]
    rows = [r for path in as_known.paths for r in path]
    # Rejected edges are shown too, so a "no" answer still explains itself on the timeline and the graph.
    rejected_rows = [deps.ledger.get(r["fact_id"]) for r in as_known.rejected[:6]]
    rejected_rows = [r for r in rejected_rows if r is not None]

    def build():
        timeline = _timeline(deps.ledger, rows + rejected_rows)
        nodes = {state["member_id"]: {"id": state["member_id"], "type": "member", "label": state.get("member_label", state["member_id"])}}
        edges = []

        def add_node(node_id: str) -> None:
            if node_id not in nodes:
                entity = deps.repo.entity(node_id)
                nodes[node_id] = {"id": node_id, "type": entity["entity_type"] if entity else "unknown",
                                  "label": entity["display_name"] if entity else node_id}

        for path in as_known.paths[:1]:
            for row in path:
                add_node(row.subject_id)
                add_node(row.object_id)
                edges.append({"from": row.subject_id, "to": row.object_id, "predicate": row.predicate,
                              "fact_id": row.fact_id, "status": row.status})
        for row in rejected_rows:
            add_node(row.subject_id)
            add_node(row.object_id)
            reason = next((r["reason"] for r in as_known.rejected if r["fact_id"] == row.fact_id), "rejected")
            edges.append({"from": row.subject_id, "to": row.object_id, "predicate": row.predicate,
                          "fact_id": row.fact_id, "status": "rejected", "reason": reason})
        return timeline, list(nodes.values()), edges

    timeline, nodes, edges = await asyncio.to_thread(build)
    return {
        "evidence": [_evidence(r) for r in rows],
        "path": [[_evidence(r) for r in path] for path in as_known.paths],
        "rejected": as_known.rejected,
        "timeline": timeline,
        "graph": {"nodes": nodes, "edges": edges},
        "conflicts_touching_answer": state.get("blocking_conflicts", []),
    }

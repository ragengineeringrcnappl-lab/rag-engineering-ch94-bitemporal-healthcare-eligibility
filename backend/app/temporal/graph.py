"""Temporal graph traversal.

The graph is the set of temporal facts: nodes are entities (member, plan, provider, benefit),
edges are facts. A question is answered by walking a fixed path specification from the member.
Every edge must pass the temporal join test at (valid_at, known_as_of). An edge that fails is
recorded with its reason instead of silently joined, so the auditor can see why a path was rejected.

Rules enforced here:
* No join on entity IDs alone. Each edge is checked against both timelines.
* Traversal never walks into another member. Member edges can only leave the start member.
* Edges the caller cannot read are skipped without being reported, so denial does not leak data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable

from app.temporal.model import FactRow, join_rejection


@dataclass(frozen=True)
class Step:
    predicate: str
    direction: str  # "out": subject -> object. "in": object <- subject.
    target: str | None = None  # name of the query target the last hop must reach
    require_value: str | None = None  # the edge's value must equal this (e.g. authorization "approved")


PATH_SPECS: dict[str, tuple[Step, ...]] = {
    # member -enrolled_in-> plan <-in_network_with- provider
    "in_network": (Step("enrolled_in", "out"), Step("in_network_with", "in", target="provider_id")),
    # member -enrolled_in-> plan -includes_benefit-> benefit
    "benefit_coverage": (Step("enrolled_in", "out"), Step("includes_benefit", "out", target="benefit_id")),
    # member -authorized_for-> benefit
    "authorization": (Step("authorized_for", "out", target="benefit_id", require_value="approved"),),
}


@dataclass
class TraversalResult:
    matched: bool
    paths: list[list[FactRow]] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    examined: int = 0


class FactSource:
    """Structural type: anything with fetch_out(subject, predicate) and fetch_in(object, predicate)."""

    def fetch_out(self, subject_id: str, predicate: str) -> list[FactRow]:  # pragma: no cover - interface
        raise NotImplementedError

    def fetch_in(self, object_id: str, predicate: str) -> list[FactRow]:  # pragma: no cover - interface
        raise NotImplementedError


def _rejection_record(row: FactRow, reason: str) -> dict:
    return {
        "fact_id": row.fact_id,
        "predicate": row.predicate,
        "subject_id": row.subject_id,
        "object_id": row.object_id,
        "reason": reason,
        "valid_from": row.valid_from.isoformat(),
        "valid_to": row.valid_to.isoformat() if row.valid_to else None,
        "recorded_from": row.recorded_from.isoformat(),
        "recorded_to": row.recorded_to.isoformat() if row.recorded_to else None,
    }


def traverse(
    source: FactSource,
    spec: tuple[Step, ...],
    *,
    start_member: str,
    targets: dict[str, str],
    valid_at: date,
    known_as_of: datetime,
    can_read: Callable[[FactRow], bool] = lambda row: True,
) -> TraversalResult:
    frontier: list[tuple[str, list[FactRow]]] = [(start_member, [])]
    result = TraversalResult(matched=False)

    for index, step in enumerate(spec):
        is_last = index == len(spec) - 1
        wanted = targets.get(step.target) if (is_last and step.target) else None
        next_frontier: list[tuple[str, list[FactRow]]] = []
        for node, path in frontier:
            if step.direction == "out":
                candidates = source.fetch_out(node, step.predicate)
            else:
                candidates = source.fetch_in(node, step.predicate)
            for row in candidates:
                if not can_read(row):
                    continue
                next_node = row.object_id if step.direction == "out" else row.subject_id
                if wanted is not None and next_node != wanted:
                    continue
                result.examined += 1
                if step.require_value is not None and row.value != step.require_value:
                    result.rejected.append(_rejection_record(row, "value_mismatch"))
                    continue
                reason = join_rejection(row, valid_at, known_as_of)
                if reason is not None:
                    result.rejected.append(_rejection_record(row, reason))
                    continue
                next_frontier.append((next_node, path + [row]))
        frontier = next_frontier

    result.paths = [path for _, path in frontier]
    result.matched = bool(result.paths)
    return result

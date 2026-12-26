"""Bitemporal model: the row type and the interval rules every other module relies on.

Two independent timelines:
* valid time (valid_from, valid_to): dates when the fact was true in the real world.
* transaction time (recorded_from, recorded_to): when this system believed the fact.

Every interval is half-open, [from, to). A NULL upper bound means open-ended.
Rows are never overwritten. A correction or retraction inserts a new row and closes the
transaction-time interval of the row it supersedes exactly once (see db/schema.sql trigger).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any, Optional

PREDICATES = ("enrolled_in", "in_network_with", "includes_benefit", "authorized_for")

# Predicates whose values must be unique per subject (or subject+object). Overlapping
# contradictory facts for these predicates are routed to the data steward.
FUNCTIONAL_PREDICATES = {
    "enrolled_in": "object",  # one plan at a time per member
    "authorized_for": "value",  # one decision per member and benefit
}

# Access scope each predicate must carry. Member facts are scoped to the member they describe.
REQUIRED_SCOPE = {
    "enrolled_in": "member",
    "authorized_for": "member",
    "in_network_with": "network",
    "includes_benefit": "benefit-public",
}

SCOPE_PATTERN = re.compile(r"member:[A-Za-z0-9-]+|network|benefit-public")


@dataclass(frozen=True)
class FactRow:
    fact_id: str
    subject_id: str
    predicate: str
    object_id: str
    value: Optional[str]
    valid_from: date
    valid_to: Optional[date]
    recorded_from: datetime
    recorded_to: Optional[datetime]
    source_id: str
    source_version: int
    status: str  # asserted | corrected | retracted
    supersedes_fact_id: Optional[str]
    access_scope: str
    tenant_id: str

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["valid_from"] = self.valid_from.isoformat()
        out["valid_to"] = self.valid_to.isoformat() if self.valid_to else None
        out["recorded_from"] = self.recorded_from.isoformat()
        out["recorded_to"] = self.recorded_to.isoformat() if self.recorded_to else None
        return out


def valid_contains(row: FactRow, valid_at: date) -> bool:
    return row.valid_from <= valid_at and (row.valid_to is None or valid_at < row.valid_to)


def recorded_contains(row: FactRow, known_as_of: datetime) -> bool:
    return row.recorded_from <= known_as_of and (row.recorded_to is None or known_as_of < row.recorded_to)


def visible(row: FactRow, valid_at: date, known_as_of: datetime) -> bool:
    """True when the row describes the world at valid_at as the system knew it at known_as_of."""
    return valid_contains(row, valid_at) and recorded_contains(row, known_as_of)


def believed_at(row: FactRow, known_as_of: datetime) -> bool:
    """True when the row was part of the system's beliefs at known_as_of (any valid time)."""
    return recorded_contains(row, known_as_of)


def intervals_overlap(a: FactRow, b: FactRow) -> bool:
    a_end = a.valid_to or date.max
    b_end = b.valid_to or date.max
    return a.valid_from < b_end and b.valid_from < a_end


def join_rejection(row: FactRow, valid_at: date, known_as_of: datetime) -> Optional[str]:
    """Why a candidate edge cannot join a path at (valid_at, known_as_of). None means it may join.

    Used by the graph traversal so no edge is joined only because its entity IDs match.
    """
    if row.recorded_from > known_as_of:
        return "not_yet_recorded"
    if row.recorded_to is not None and known_as_of >= row.recorded_to:
        return "superseded_as_of_known_time"
    if row.valid_from > valid_at:
        return "not_yet_effective"
    if row.valid_to is not None and valid_at >= row.valid_to:
        return "expired"
    if row.status == "retracted":
        return "retracted"
    return None


def chain_for(rows: list[FactRow], fact_id: str) -> list[FactRow]:
    """All versions linked by supersedes_fact_id to fact_id, oldest first."""
    by_id = {r.fact_id: r for r in rows}
    if fact_id not in by_id:
        return []
    root = fact_id
    while by_id[root].supersedes_fact_id and by_id[root].supersedes_fact_id in by_id:
        root = by_id[root].supersedes_fact_id
    members = {root}
    changed = True
    while changed:
        changed = False
        for r in rows:
            if r.supersedes_fact_id in members and r.fact_id not in members:
                members.add(r.fact_id)
                changed = True
    ordered = [r for r in rows if r.fact_id in members]
    return sorted(ordered, key=lambda r: (r.recorded_from, r.fact_id))

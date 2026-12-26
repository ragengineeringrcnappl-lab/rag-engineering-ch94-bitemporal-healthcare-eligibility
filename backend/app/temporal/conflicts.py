"""Conflict detection on the beliefs held at one transaction time.

Conflicts are derived, not stored: they are recomputed from the ledger each time, so a conflict
disappears as soon as a steward retracts or corrects one side. Two facts conflict when:
* the predicate is functional (see model.FUNCTIONAL_PREDICATES),
* they describe the same subject (and object, for authorized_for) and disagree on the key value,
* and their valid-time intervals overlap.
Touching intervals (one ends the day the other starts) are not a conflict.
"""

from __future__ import annotations

from datetime import date, datetime
from itertools import combinations

from app.temporal.model import FUNCTIONAL_PREDICATES, FactRow, believed_at, intervals_overlap


def _key(row: FactRow) -> tuple:
    if row.predicate == "enrolled_in":
        return (row.subject_id, row.predicate)
    return (row.subject_id, row.predicate, row.object_id)


def _conflicting_value(row: FactRow) -> str:
    return row.object_id if FUNCTIONAL_PREDICATES[row.predicate] == "object" else (row.value or "")


def detect_conflicts(rows: list[FactRow], known_as_of: datetime) -> list[dict]:
    beliefs = [r for r in rows if believed_at(r, known_as_of) and r.status != "retracted"]
    groups: dict[tuple, list[FactRow]] = {}
    for row in beliefs:
        if row.predicate in FUNCTIONAL_PREDICATES:
            groups.setdefault(_key(row), []).append(row)

    conflicts: list[dict] = []
    for key, members in groups.items():
        for a, b in combinations(sorted(members, key=lambda r: r.fact_id), 2):
            if _conflicting_value(a) == _conflicting_value(b):
                continue
            if not intervals_overlap(a, b):
                continue
            start = max(a.valid_from, b.valid_from)
            ends = [e for e in (a.valid_to, b.valid_to) if e is not None]
            end = min(ends) if ends else None
            conflicts.append({
                "subject_id": a.subject_id,
                "predicate": a.predicate,
                "fact_ids": [a.fact_id, b.fact_id],
                "values": [_conflicting_value(a), _conflicting_value(b)],
                "overlap_valid_from": start.isoformat(),
                "overlap_valid_to": end.isoformat() if end else None,
                "kind": "overlapping_contradiction",
                "route_to": "data_steward",
            })
    return conflicts


def conflicts_touching(conflicts: list[dict], fact_ids: set[str]) -> list[dict]:
    return [c for c in conflicts if fact_ids & set(c["fact_ids"])]


def overlaps_at(conflict: dict, valid_at: date) -> bool:
    start = date.fromisoformat(conflict["overlap_valid_from"])
    end = conflict["overlap_valid_to"]
    return start <= valid_at and (end is None or valid_at < date.fromisoformat(end))

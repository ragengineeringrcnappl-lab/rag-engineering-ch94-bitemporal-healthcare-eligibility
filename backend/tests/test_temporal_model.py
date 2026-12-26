"""Interval rules: half-open boundaries on both timelines, join rejections and history chains."""

from datetime import date

import pytest

from app.temporal.model import (FactRow, chain_for, intervals_overlap, join_rejection, believed_at,
                                recorded_contains, valid_contains, visible)
from tests.helpers import utc


def row(**overrides) -> FactRow:
    base = dict(fact_id="F-T", subject_id="M-1001", predicate="enrolled_in", object_id="PLN-GOLD-2025",
                value=None, valid_from=date(2025, 1, 1), valid_to=date(2026, 1, 1),
                recorded_from=utc("2024-12-15T09:00:00Z"), recorded_to=None, source_id="EDI-834-ENROLL",
                source_version=1, status="asserted", supersedes_fact_id=None, access_scope="member:M-1001",
                tenant_id="health-plan-main")
    base.update(overrides)
    return FactRow(**base)


def test_valid_time_start_is_inclusive_and_end_is_exclusive():
    r = row()
    assert valid_contains(r, date(2025, 1, 1))
    assert valid_contains(r, date(2025, 12, 31))
    assert not valid_contains(r, date(2026, 1, 1))
    assert not valid_contains(r, date(2024, 12, 31))


def test_open_ended_valid_time_never_expires():
    assert valid_contains(row(valid_to=None), date(2099, 1, 1))


def test_transaction_time_boundaries_are_half_open():
    r = row(recorded_to=utc("2025-02-10T14:00:00Z"))
    assert recorded_contains(r, utc("2025-02-10T13:59:59Z"))
    assert not recorded_contains(r, utc("2025-02-10T14:00:00Z"))
    assert not recorded_contains(r, utc("2024-12-14T23:59:59Z"))


def test_visible_needs_both_timelines():
    r = row(recorded_to=utc("2025-02-10T14:00:00Z"))
    assert visible(r, date(2025, 2, 15), utc("2025-02-01T00:00:00Z"))
    assert not visible(r, date(2025, 2, 15), utc("2025-02-10T14:00:00Z"))
    assert not visible(r, date(2026, 6, 1), utc("2025-02-01T00:00:00Z"))


def test_believed_ignores_valid_time():
    assert believed_at(row(valid_from=date(2030, 1, 1)), utc("2025-01-01T00:00:00Z"))


@pytest.mark.parametrize("kwargs,known,valid,reason", [
    (dict(recorded_from=utc("2025-03-01T00:00:00Z")), utc("2025-02-01T00:00:00Z"), date(2025, 2, 1), "not_yet_recorded"),
    (dict(recorded_to=utc("2025-02-10T14:00:00Z")), utc("2025-02-10T14:00:00Z"), date(2025, 2, 15), "superseded_as_of_known_time"),
    (dict(valid_from=date(2026, 7, 1), valid_to=None), utc("2026-12-26T00:00:00Z"), date(2026, 3, 1), "not_yet_effective"),
    (dict(valid_from=date(2024, 1, 1), valid_to=date(2025, 1, 1)), utc("2026-12-26T00:00:00Z"), date(2025, 6, 1), "expired"),
    (dict(status="retracted"), utc("2026-12-26T00:00:00Z"), date(2025, 6, 1), "retracted"),
])
def test_join_rejection_reasons(kwargs, known, valid, reason):
    assert join_rejection(row(**kwargs), valid, known) == reason


def test_join_accepts_edge_inside_both_timelines():
    assert join_rejection(row(), date(2025, 6, 1), utc("2026-12-26T00:00:00Z")) is None


def test_touching_intervals_do_not_overlap():
    a = row(valid_from=date(2025, 1, 1), valid_to=date(2025, 9, 1))
    b = row(fact_id="F-U", valid_from=date(2025, 9, 1), valid_to=None)
    assert not intervals_overlap(a, b)
    assert intervals_overlap(a, row(fact_id="F-O", valid_from=date(2025, 8, 31), valid_to=None))


def test_chain_for_returns_versions_oldest_first_from_any_member_of_the_chain():
    original = row(fact_id="F-1", recorded_to=utc("2025-02-10T14:00:00Z"))
    corrected = row(fact_id="F-2", status="corrected", supersedes_fact_id="F-1",
                    recorded_from=utc("2025-02-10T14:00:00Z"), valid_from=date(2025, 3, 1))
    unrelated = row(fact_id="F-9", subject_id="M-1002")
    rows = [corrected, original, unrelated]
    assert [r.fact_id for r in chain_for(rows, "F-2")] == ["F-1", "F-2"]
    assert [r.fact_id for r in chain_for(rows, "F-1")] == ["F-1", "F-2"]
    assert chain_for(rows, "F-404") == []

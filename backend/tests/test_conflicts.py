"""Overlapping contradictory facts are routed to a steward. Touching or retracted facts are not conflicts."""

from datetime import date

from app.temporal import rules
from app.temporal.conflicts import conflicts_touching, detect_conflicts, overlaps_at
from app.temporal.memory_ledger import MemoryLedger
from tests.helpers import seeded_ledger, utc

NOW = utc("2026-12-26T00:00:00Z")


def test_overlapping_enrollments_in_two_plans_are_a_conflict():
    ledger = seeded_ledger()
    found = detect_conflicts(ledger.fetch_subject("M-1003"), NOW)
    assert len(found) == 1
    assert found[0]["fact_ids"] == ["F-0014", "F-0015"]
    assert found[0]["overlap_valid_from"] == "2025-06-01"
    assert found[0]["overlap_valid_to"] == "2025-10-01"
    assert found[0]["route_to"] == "data_steward"


def test_conflict_blocks_only_when_the_service_date_is_inside_the_overlap():
    found = detect_conflicts(seeded_ledger().fetch_subject("M-1003"), NOW)
    assert overlaps_at(found[0], date(2025, 7, 15))
    assert not overlaps_at(found[0], date(2025, 5, 15))
    assert conflicts_touching(found, {"F-0014"}) == found


def test_touching_intervals_for_the_same_member_are_not_a_conflict():
    found = detect_conflicts(seeded_ledger().fetch_subject("M-1002"), NOW)
    assert found == []


def test_conflict_is_still_visible_as_known_before_the_steward_retracted_one_side():
    ledger = seeded_ledger()
    ledger.retract_fact("F-0015", recorded_at=utc("2026-01-10T00:00:00Z"), reason="wrong feed", actor="ds-nguyen")
    assert detect_conflicts(ledger.fetch_subject("M-1003"), NOW) == []
    assert len(detect_conflicts(ledger.fetch_subject("M-1003"), utc("2025-12-01T00:00:00Z"))) == 1


def test_non_functional_predicates_do_not_conflict():
    ledger = MemoryLedger()
    for plan in ("PLN-GOLD-2025", "PLN-SILVER-HMO"):
        ledger.assert_fact({"subject_id": "PRV-101", "predicate": "in_network_with", "object_id": plan,
                            "valid_from": date(2025, 1, 1), "valid_to": None, "source_id": "PROVIDER-DIR-2025",
                            "source_version": 1, "access_scope": "network"}, recorded_at=utc("2024-12-01T00:00:00Z"))
    assert detect_conflicts(ledger.fetch_subject("PRV-101"), NOW) == []


def test_authorization_disagreement_is_a_conflict_and_correction_resolves_it():
    ledger = MemoryLedger()
    base = {"subject_id": "M-2003", "predicate": "authorized_for", "object_id": "BEN-PT", "valid_from": date(2025, 2, 1),
            "valid_to": None, "source_id": "AUTH-PA-2025", "source_version": 1, "access_scope": "member:M-2003"}
    a = ledger.assert_fact(dict(base, value="approved"), recorded_at=utc("2025-01-20T00:00:00Z"))
    ledger.assert_fact(dict(base, value="denied", source_id="AUTH-PA-2025B"), recorded_at=utc("2025-01-25T00:00:00Z"))
    assert len(detect_conflicts(ledger.fetch_subject("M-2003"), NOW)) == 1
    ledger.retract_fact(a.fact_id, recorded_at=utc("2025-01-26T00:00:00Z"), reason="duplicate", actor="ds-nguyen")
    assert detect_conflicts(ledger.fetch_subject("M-2003"), NOW) == []


def test_resolution_retraction_is_refused_twice():
    import pytest

    ledger = seeded_ledger()
    ledger.retract_fact("F-0015", recorded_at=utc("2026-01-10T00:00:00Z"), reason="wrong feed")
    with pytest.raises(rules.LedgerError):
        ledger.retract_fact("F-0015", recorded_at=utc("2026-01-11T00:00:00Z"), reason="again")

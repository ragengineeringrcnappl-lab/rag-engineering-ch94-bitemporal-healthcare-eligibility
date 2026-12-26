"""Temporal graph traversal over the seeded history: valid time, known-as-of, joins and isolation."""

from datetime import date

from app.security.access import Principal
from app.temporal.graph import PATH_SPECS, traverse
from tests.helpers import principal, seeded_ledger, utc

NOW = utc("2026-12-26T00:00:00Z")


def in_network(ledger, member, provider, valid, known=NOW, can_read=lambda r: True):
    return traverse(ledger, PATH_SPECS["in_network"], start_member=member, targets={"provider_id": provider},
                    valid_at=valid, known_as_of=known, can_read=can_read)


def test_historical_valid_time_returns_the_effective_relationship():
    result = in_network(seeded_ledger(), "M-1001", "PRV-101", date(2025, 6, 1))
    assert result.matched
    assert [r.fact_id for r in result.paths[0]] == ["F-0002", "F-0005"]


def test_current_corrected_history_removes_the_pre_correction_enrollment():
    result = in_network(seeded_ledger(), "M-1001", "PRV-101", date(2025, 2, 15))
    assert not result.matched


def test_known_as_of_reconstructs_what_was_believed_before_the_correction():
    result = in_network(seeded_ledger(), "M-1001", "PRV-101", date(2025, 2, 15), known=utc("2025-02-01T00:00:00Z"))
    assert result.matched
    assert result.paths[0][0].fact_id == "F-0001"


def test_not_yet_effective_provider_edge_is_rejected_with_reason():
    result = in_network(seeded_ledger(), "M-1002", "PRV-102", date(2026, 3, 1))
    assert not result.matched
    assert any(r["fact_id"] == "F-0006" and r["reason"] == "not_yet_effective" for r in result.rejected)


def test_expired_provider_edge_is_rejected_even_though_ids_match():
    result = in_network(seeded_ledger(), "M-1001", "PRV-201", date(2025, 6, 1))
    assert not result.matched
    assert any(r["fact_id"] == "F-0007" and r["reason"] == "expired" for r in result.rejected)


def test_provider_in_a_different_plan_is_not_joined_on_plan_id_alone():
    result = in_network(seeded_ledger(), "M-1001", "PRV-202", date(2025, 6, 1))
    assert not result.matched
    # PRV-202 is in the silver plan only. No edge from the member's gold plan is ever joined to it.
    assert all(r["subject_id"] != "PRV-202" for r in result.rejected)
    assert not any(r["object_id"] == "PLN-SILVER-HMO" for r in result.rejected)


def test_authorization_retracted_as_known_now_but_approved_as_known_before():
    ledger = seeded_ledger()
    before = traverse(ledger, PATH_SPECS["authorization"], start_member="M-1004",
                      targets={"benefit_id": "BEN-PT"}, valid_at=date(2025, 7, 1), known_as_of=utc("2025-06-15T00:00:00Z"))
    now = traverse(ledger, PATH_SPECS["authorization"], start_member="M-1004",
                   targets={"benefit_id": "BEN-PT"}, valid_at=date(2025, 7, 1), known_as_of=NOW)
    assert before.matched and before.paths[0][0].fact_id == "F-0012"
    assert not now.matched
    assert any(r["reason"] == "retracted" for r in now.rejected)


def test_denied_correction_is_not_an_approval():
    result = traverse(seeded_ledger(), PATH_SPECS["authorization"], start_member="M-1002",
                      targets={"benefit_id": "BEN-PT"}, valid_at=date(2025, 3, 1), known_as_of=NOW)
    assert not result.matched
    assert any(r["fact_id"] == "F-0017" and r["reason"] == "value_mismatch" for r in result.rejected)


def test_benefit_coverage_walks_member_plan_benefit():
    result = traverse(seeded_ledger(), PATH_SPECS["benefit_coverage"], start_member="M-1001",
                      targets={"benefit_id": "BEN-PT"}, valid_at=date(2025, 6, 1), known_as_of=NOW)
    assert result.matched
    assert [r.fact_id for r in result.paths[0]] == ["F-0002", "F-0010"]


def test_traversal_never_enters_another_member_neighbourhood():
    result = in_network(seeded_ledger(), "M-1001", "PRV-101", date(2025, 6, 1))
    touched = {r.subject_id for path in result.paths for r in path} | {r.object_id for path in result.paths for r in path}
    assert not touched & {"M-1002", "M-1003", "M-1004", "M-1005"}


def test_fact_the_caller_cannot_read_is_skipped_without_a_rejection_record():
    provider_relations = principal("pr-lopez")
    result = in_network(seeded_ledger(), "M-1001", "PRV-101", date(2025, 6, 1),
                        can_read=provider_relations.can_read_fact)
    assert not result.matched
    assert result.examined == 0
    assert result.rejected == []


def test_path_specs_are_declared_for_every_question_type():
    assert set(PATH_SPECS) == {"in_network", "benefit_coverage", "authorization"}
    assert PATH_SPECS["in_network"][1].direction == "in"

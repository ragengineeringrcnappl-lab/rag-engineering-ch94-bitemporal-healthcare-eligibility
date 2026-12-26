"""Ledger rules on the in-memory ledger: corrections, retractions, no-overwrite history and rejections."""

from dataclasses import replace
from datetime import date

import pytest

from app.temporal import rules
from app.temporal.memory_ledger import MemoryLedger
from tests.helpers import seeded_ledger, utc

NOW = utc("2026-12-26T00:00:00Z")


def enrollment(**overrides) -> dict:
    base = {"subject_id": "M-2001", "predicate": "enrolled_in", "object_id": "PLN-GOLD-2025",
            "valid_from": date(2025, 1, 1), "valid_to": date(2026, 1, 1), "source_id": "EDI-834-ENROLL",
            "source_version": 1, "access_scope": "member:M-2001"}
    base.update(overrides)
    return base


def test_retroactive_correction_changes_current_view_but_not_prior_knowledge():
    ledger = MemoryLedger()
    original = ledger.assert_fact(enrollment(), recorded_at=utc("2024-12-15T09:00:00Z"))
    ledger.correct_fact(original.fact_id, {"valid_from": date(2025, 3, 1)},
                        recorded_at=utc("2025-02-10T14:00:00Z"), reason="employer letter")

    # What the system believed on 2025-02-01 about 2025-01-15 is unchanged.
    prior = [r for r in ledger.fetch_out("M-2001", "enrolled_in")
             if r.valid_from <= date(2025, 1, 15) and utc("2025-02-01T00:00:00Z") >= r.recorded_from
             and (r.recorded_to is None or utc("2025-02-01T00:00:00Z") < r.recorded_to)]
    assert [r.fact_id for r in prior] == [original.fact_id]

    # The current interpretation of 2025-01-15 no longer shows enrollment.
    current = [r for r in ledger.fetch_believed(NOW) if r.subject_id == "M-2001" and r.valid_from <= date(2025, 1, 15)
               and (r.valid_to is None or date(2025, 1, 15) < r.valid_to)]
    assert current == []


def test_correction_keeps_old_version_and_closes_only_its_transaction_time():
    ledger = MemoryLedger()
    original = ledger.assert_fact(enrollment(), recorded_at=utc("2024-12-15T09:00:00Z"))
    before = ledger.get(original.fact_id)
    corrected = ledger.correct_fact(original.fact_id, {"valid_from": date(2025, 3, 1)},
                                    recorded_at=utc("2025-02-10T14:00:00Z"), reason="late letter")
    after = ledger.get(original.fact_id)
    assert after == replace(before, recorded_to=utc("2025-02-10T14:00:00Z"))
    assert corrected.supersedes_fact_id == original.fact_id
    assert corrected.status == "corrected"
    assert corrected.source_version == 2
    assert len(ledger.history(original.fact_id)) == 2


def test_retraction_is_a_visible_linked_row_and_the_original_is_kept():
    ledger = MemoryLedger()
    auth = ledger.assert_fact({"subject_id": "M-2002", "predicate": "authorized_for", "object_id": "BEN-PT",
                               "value": "approved", "valid_from": date(2025, 6, 1), "valid_to": None,
                               "source_id": "AUTH-PA-2025", "source_version": 1, "access_scope": "member:M-2002"},
                              recorded_at=utc("2025-05-20T11:00:00Z"))
    retraction = ledger.retract_fact(auth.fact_id, recorded_at=utc("2025-07-02T09:30:00Z"),
                                     reason="duplicate request", actor="ds-nguyen")
    assert retraction.status == "retracted"
    assert retraction.supersedes_fact_id == auth.fact_id
    assert ledger.get(auth.fact_id).recorded_to == utc("2025-07-02T09:30:00Z")
    # Newest first, and the lookup finds events by the original fact or by the retraction that refers to it.
    assert [e["action"] for e in ledger.events(auth.fact_id)] == ["retracted", "asserted"]
    assert ledger.events(retraction.fact_id)[0]["reason"] == "duplicate request"


def test_cannot_correct_a_superseded_version():
    ledger = MemoryLedger()
    original = ledger.assert_fact(enrollment(), recorded_at=utc("2024-12-15T09:00:00Z"))
    ledger.correct_fact(original.fact_id, {"valid_from": date(2025, 3, 1)}, recorded_at=utc("2025-02-10T14:00:00Z"),
                        reason="first fix")
    with pytest.raises(rules.LedgerError) as err:
        ledger.correct_fact(original.fact_id, {"valid_from": date(2025, 4, 1)},
                            recorded_at=utc("2025-03-01T00:00:00Z"), reason="second fix")
    assert err.value.code == "NOT_CURRENT"


def test_cannot_correct_or_retract_a_retracted_fact():
    ledger = MemoryLedger()
    original = ledger.assert_fact(enrollment(), recorded_at=utc("2024-12-15T09:00:00Z"))
    ledger.retract_fact(original.fact_id, recorded_at=utc("2025-01-01T00:00:00Z"), reason="entered in error")
    retraction_id = ledger.fetch_out("M-2001", "enrolled_in")[-1].fact_id
    with pytest.raises(rules.LedgerError) as err:
        ledger.correct_fact(retraction_id, {"valid_from": date(2025, 5, 1)}, recorded_at=utc("2025-02-01T00:00:00Z"),
                            reason="try again")
    assert err.value.code == "RETRACTED"


def test_backdated_transaction_time_is_rejected():
    ledger = MemoryLedger()
    original = ledger.assert_fact(enrollment(), recorded_at=utc("2025-02-01T00:00:00Z"))
    with pytest.raises(rules.LedgerError) as err:
        ledger.correct_fact(original.fact_id, {"valid_from": date(2025, 3, 1)},
                            recorded_at=utc("2025-01-01T00:00:00Z"), reason="before it existed")
    assert err.value.code == "BACKDATED_TRANSACTION"


def test_unknown_fact_is_not_found():
    with pytest.raises(rules.LedgerError) as err:
        MemoryLedger().retract_fact("F-404", recorded_at=NOW, reason="nothing here")
    assert err.value.code == "NOT_FOUND"


@pytest.mark.parametrize("fact,code", [
    (enrollment(valid_from=date(2026, 1, 1), valid_to=date(2025, 1, 1)), "INVALID_INTERVAL"),
    (enrollment(valid_to=date(2025, 1, 1)), "INVALID_INTERVAL"),
    (enrollment(predicate="guesses_about"), "UNKNOWN_PREDICATE"),
    (enrollment(access_scope="member:M-9999"), "SCOPE_MISMATCH"),
    (enrollment(access_scope="network"), "SCOPE_MISMATCH"),
    (enrollment(access_scope="member; DROP"), "INVALID_SCOPE"),
    (enrollment(object_id=""), "MISSING_ENTITY"),
])
def test_invalid_new_facts_are_rejected(fact, code):
    with pytest.raises(rules.LedgerError) as err:
        MemoryLedger().assert_fact(fact, recorded_at=NOW)
    assert err.value.code == code


def test_correction_cannot_change_subject_or_scope():
    ledger = MemoryLedger()
    original = ledger.assert_fact(enrollment(), recorded_at=utc("2024-12-15T09:00:00Z"))
    with pytest.raises(rules.LedgerError) as err:
        ledger.correct_fact(original.fact_id, {"access_scope": "network"}, recorded_at=utc("2025-02-10T00:00:00Z"),
                            reason="sneaky")
    assert err.value.code == "NOT_CORRECTABLE"


def test_correction_with_empty_reason_is_refused_by_the_agent_rules():
    import asyncio

    from app.agents import correction_agent
    from tests.helpers import make_deps, principal

    deps = make_deps(MemoryLedger())
    with pytest.raises(rules.LedgerError) as err:
        asyncio.run(correction_agent.correct_fact(deps, principal("ds-nguyen"), "F-1", {}, "  ", NOW))
    assert err.value.code == "REASON_REQUIRED"


def test_seeded_ledger_has_the_documented_history():
    ledger = seeded_ledger()
    assert ledger.get("F-0001").recorded_to == utc("2025-02-10T14:00:00Z")
    assert ledger.get("F-0002").status == "corrected"
    assert ledger.get("F-0012").recorded_to == utc("2025-07-02T09:30:00Z")
    assert ledger.get("F-0013").status == "retracted"
    assert ledger.get("F-0017").supersedes_fact_id == "F-0016"
    assert len(ledger.history("F-0001")) == 2
    assert len(ledger.history("F-0012")) == 2

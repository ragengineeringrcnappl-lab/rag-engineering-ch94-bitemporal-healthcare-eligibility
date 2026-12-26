"""Access scopes, role gates and identity resolution. Ambiguity is surfaced, never guessed."""

import asyncio

from app.agents import identity_agent
from app.security.access import ACTION_ROLES
from tests.helpers import ask, make_deps, principal, seeded_ledger, utc, FakeRepo
from datetime import date


def test_member_service_is_limited_to_its_panel():
    rivera = principal("ms-rivera")
    assert rivera.can_read_member("M-1001")
    assert rivera.can_read_member("M-1002")
    assert not rivera.can_read_member("M-1003")


def test_claims_auditor_reads_every_member_but_not_erasure():
    khan = principal("ca-khan")
    assert khan.can_read_member("M-1005")
    assert khan.has_role_for("audit")
    assert not khan.has_role_for("erase")
    assert not khan.has_role_for("write")


def test_provider_relations_has_network_access_and_no_member_scope():
    lopez = principal("pr-lopez")
    assert lopez.can_read_scope("network")
    assert lopez.can_read_scope("benefit-public")
    assert not lopez.can_read_member("M-1001")
    assert lopez.has_role_for("query")


def test_compliance_officer_can_erase_and_audit_but_not_query_coverage():
    patel = principal("co-patel")
    assert patel.has_role_for("erase") and patel.has_role_for("audit")
    assert not patel.has_role_for("query")
    assert not patel.can_read_member("M-1001")


def test_only_data_stewards_write_and_ingest():
    assert ACTION_ROLES["write"] == {"data_steward"}
    assert ACTION_ROLES["ingest"] == {"data_steward"}
    assert not principal("ca-khan").has_role_for("write")


def test_scope_denied_question_returns_no_evidence_and_no_graph():
    deps = make_deps(seeded_ledger(), FakeRepo.from_fixtures())
    out = ask(deps, "ms-rivera", member_ref="M-1003", provider_ref="PRV-101",
              valid_at=date(2025, 5, 15), known_as_of=utc("2026-12-26T00:00:00Z"))
    assert out["verdict"] == "scope_denied"
    assert out.get("evidence", []) == []
    assert out.get("rejected", []) == []
    assert out["audited"] is True
    assert "M-1003" not in out.get("answer", "")


def test_provider_relations_cannot_ask_about_any_member():
    deps = make_deps()
    out = ask(deps, "pr-lopez", member_ref="M-1001", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    assert out["verdict"] == "scope_denied"
    assert out.get("evidence", []) == []


def test_ambiguous_member_alias_is_surfaced_not_guessed():
    deps = make_deps()
    out = ask(deps, "ca-khan", member_ref="EDI-834:EDI-DUP-55", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    assert out["verdict"] == "ambiguous"
    assert out["identity"]["member"]["status"] == "ambiguous"
    assert {c["entity_id"] for c in out["identity"]["member"]["candidates"]} == {"M-1003", "M-1005"}
    assert out.get("evidence", []) == []


def test_resolvable_alias_maps_to_one_member():
    deps = make_deps()
    out = ask(deps, "ms-rivera", member_ref="EDI-834:EDI-A-7781", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    assert out["identity"]["member"]["status"] == "resolved"
    assert out["verdict"] == "in_network"


def test_ambiguous_provider_directory_name_is_surfaced():
    deps = make_deps()
    out = ask(deps, "ca-khan", member_ref="M-1001", provider_ref="PROVIDER-DIR:RIVERSIDE CLINIC",
              valid_at=date(2025, 6, 1))
    assert out["verdict"] == "ambiguous"
    assert len(out["identity"]["provider"]["candidates"]) == 2


def test_unknown_reference_is_not_found():
    deps = make_deps()
    out = ask(deps, "ca-khan", member_ref="M-9999", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    assert out["verdict"] == "not_found"


def test_erased_member_returns_erased_without_a_name():
    repo = FakeRepo.from_fixtures()
    deps = make_deps(seeded_ledger(), repo)
    repo.erase_member("M-1002", "co-patel", "right to erasure", "ER-1")
    out = ask(deps, "ca-khan", member_ref="M-1002", provider_ref="PRV-101", valid_at=date(2025, 10, 15))
    assert out["verdict"] == "erased"
    assert "Bravo" not in out["answer"]


def test_identity_agent_reports_each_reference_type():
    deps = make_deps()
    state = {"member_ref": "M-1001", "provider_ref": "PRV-202", "benefit_ref": "BEN-PT"}
    out = asyncio.run(identity_agent.run(state, deps))
    assert out["member_id"] == "M-1001"
    assert out["provider_id"] == "PRV-202"
    assert out["benefit_id"] == "BEN-PT"
    assert out["halt"] is False

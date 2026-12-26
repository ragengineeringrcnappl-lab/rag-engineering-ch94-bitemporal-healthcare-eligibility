"""End-to-end offline runs of the LangGraph question workflow, and the evaluation set."""

import json
from datetime import date

from tests.helpers import FIXTURES, ask, ingest, make_deps, seeded_ledger, utc, FakeRepo

ALLOWED_VERDICTS = {"in_network", "not_in_network", "covered", "not_covered", "authorized", "not_authorized",
                    "conflict_unresolved", "scope_denied"}


def _deps_with_docs():
    deps = make_deps(seeded_ledger(), FakeRepo.from_fixtures())
    ingest(deps)
    return deps


def test_answer_states_both_temporal_qualifiers_and_provenance():
    out = ask(_deps_with_docs(), "ms-rivera", member_ref="M-1001", provider_ref="PRV-101",
              valid_at=date(2025, 2, 15), known_as_of=utc("2025-02-01T00:00:00Z"))
    assert out["verdict"] == "in_network"
    assert out["current_verdict"] == "not_in_network"
    assert "valid time 2025-02-15" in out["qualifiers"]
    assert "transaction time as known on 2025-02-01" in out["qualifiers"]
    assert "Current corrected view" in out["answer"]
    fact = out["evidence"][0]
    assert fact["fact_id"] == "F-0001"
    assert fact["source_id"] == "EDI-834-ENROLL" and fact["source_version"] == 1
    assert fact["recorded_to"] == "2025-02-10T14:00:00+00:00"


def test_current_view_matches_when_nothing_was_corrected_for_that_date():
    out = ask(_deps_with_docs(), "ca-khan", member_ref="M-1001", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    assert out["verdict"] == out["current_verdict"] == "in_network"
    assert "The current corrected view gives the same answer." in out["answer"]


def test_conflicting_records_block_the_verdict():
    out = ask(_deps_with_docs(), "ca-khan", member_ref="M-1003", provider_ref="PRV-101", valid_at=date(2025, 7, 15))
    assert out["verdict"] == "conflict_unresolved"
    assert out["blocking_conflicts"][0]["route_to"] == "data_steward"


def test_documents_are_limited_by_effective_window_and_scope():
    deps = _deps_with_docs()
    out = ask(deps, "pr-lopez", member_ref="M-1001", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    assert out["verdict"] == "scope_denied"
    out = ask(deps, "ca-khan", member_ref="M-1001", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    ids = {c["doc_id"] for c in out["citations"]}
    assert "SPD-GOLD-2026" not in ids
    assert "MEMBER-NOTICE-M1001" in ids
    out = ask(deps, "ca-khan", member_ref="M-1001", provider_ref="PRV-101", valid_at=date(2026, 3, 1))
    assert "SPD-GOLD-2025" not in {c["doc_id"] for c in out["citations"]}


def test_path_and_timeline_are_explainable():
    out = ask(_deps_with_docs(), "ca-khan", member_ref="M-1001", provider_ref="PRV-101", valid_at=date(2025, 3, 10))
    assert out["graph"]["edges"][0]["predicate"] == "enrolled_in"
    assert {n["id"] for n in out["graph"]["nodes"]} >= {"M-1001", "PLN-GOLD-2025", "PRV-101"}
    # Timeline lists every version of every edge on the path, oldest recorded first.
    assert [t["fact_id"] for t in out["timeline"]] == ["F-0005", "F-0001", "F-0002"]


def test_rejected_edges_are_reported_with_reasons_in_the_answer_payload():
    out = ask(_deps_with_docs(), "ca-khan", member_ref="M-1002", provider_ref="PRV-102", valid_at=date(2026, 3, 1))
    assert out["verdict"] == "not_in_network"
    assert any(r["reason"] == "not_yet_effective" for r in out["rejected"])


def test_every_question_is_audited_even_when_refused():
    deps = _deps_with_docs()
    before = len(deps.repo.audit)
    ask(deps, "pr-lopez", member_ref="M-1001", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    ask(deps, "ca-khan", member_ref="EDI-834:EDI-DUP-55", provider_ref="PRV-101", valid_at=date(2025, 6, 1))
    assert len(deps.repo.audit) == before + 2
    assert all("question_sha256" in a for a in deps.repo.audit[-2:])


def test_relational_engine_requires_the_baseline_to_be_configured():
    import pytest

    with pytest.raises(RuntimeError):
        ask(_deps_with_docs(), "ca-khan", member_ref="M-1001", provider_ref="PRV-101", valid_at=date(2025, 6, 1),
            engine="relational")


def test_evaluation_set_is_well_formed():
    data = json.loads((FIXTURES / "eval_queries.json").read_text(encoding="utf-8"))
    ids = [q["id"] for q in data["queries"]]
    assert len(ids) == len(set(ids)) >= 20
    for q in data["queries"]:
        assert q["expected"] in ALLOWED_VERDICTS
        assert q["principal"] in {"ms-rivera", "ca-khan", "pr-lopez", "co-patel", "ds-nguyen"}


def test_offline_graph_engine_matches_every_expected_verdict():
    """The graph engine on the seeded ledger must match all hand-derived expectations."""
    data = json.loads((FIXTURES / "eval_queries.json").read_text(encoding="utf-8"))
    deps = _deps_with_docs()
    misses = []
    for q in data["queries"]:
        kwargs = {"member_ref": q["member_id"], "valid_at": date.fromisoformat(q["valid_at"]),
                  "known_as_of": utc(q["known_as_of"]), "question_type": q["type"]}
        if q.get("provider_id"):
            kwargs["provider_ref"] = q["provider_id"]
        if q.get("benefit_id"):
            kwargs["benefit_ref"] = q["benefit_id"]
        out = ask(deps, q["principal"], **kwargs)
        if out["verdict"] != q["expected"]:
            misses.append((q["id"], out["verdict"], q["expected"]))
    assert misses == []

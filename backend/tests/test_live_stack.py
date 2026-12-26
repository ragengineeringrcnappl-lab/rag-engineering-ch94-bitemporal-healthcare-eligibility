"""End-to-end tests against the running compose stack. Skipped unless LIVE_STACK=1.

They check the PRD acceptance criteria over HTTP and, where it matters, directly in PostgreSQL:
valid-time queries, known-as-of reconstruction, retroactive correction, retraction, temporal joins that
reject expired or not-yet-effective edges, ambiguous identity, scope isolation, conflicts, erasure,
append-only storage, the relational baseline and the OpenAPI documents.
"""

import json
import os
import time
from pathlib import Path

import httpx
import pytest

LIVE = os.getenv("LIVE_STACK") == "1"
CONTROL = os.getenv("CONTROL_PLANE_URL", "http://localhost:8106")
DATA = os.getenv("DATA_PLANE_URL", "http://localhost:8107")
DATABASE_URL = os.getenv("DATABASE_URL", "")
FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures"

pytestmark = pytest.mark.skipif(not LIVE, reason="set LIVE_STACK=1 with the compose stack running")


def _token(principal_id: str) -> dict:
    r = httpx.post(f"{CONTROL}/v1/auth/login", json={"principal_id": principal_id}, timeout=15)
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _ask(principal_id: str, **body) -> httpx.Response:
    payload = {"question": "Live test question about coverage eligibility", "question_type": "in_network", **body}
    return httpx.post(f"{DATA}/v1/temporal-query", headers=_token(principal_id), json=payload, timeout=30)


def _ask_verdict(principal_id: str, **body) -> dict:
    r = _ask(principal_id, **body)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def ds():
    return _token("ds-nguyen")


@pytest.fixture
def member():
    """A fresh synthetic member per test run. Ledger writes are append-only, so each run stays independent."""
    stamp = str(int(time.time() * 1000))[-8:]
    member_id = f"M-T{stamp}"
    r = httpx.post(f"{CONTROL}/v1/entities", headers=_token("ds-nguyen"), timeout=15, json={
        "entity_id": member_id, "entity_type": "member", "name": f"Synthetic Live Member {stamp}",
        "aliases": [["EDI-834", f"LIVE-{stamp}"]]})
    assert r.status_code == 201, r.text
    return {"id": member_id, "alias": f"EDI-834:LIVE-{stamp}"}


# ----- health, sign-in and documentation -----

def test_health_and_status_are_up():
    assert httpx.get(f"{CONTROL}/health", timeout=10).json()["status"] == "ok"
    status = httpx.get(f"{DATA}/v1/status", timeout=10).json()
    assert status["facts"] >= 18
    assert status["documents"] == 5


def test_demo_principals_are_listed_with_roles():
    principals = httpx.get(f"{CONTROL}/v1/principals", timeout=10).json()["principals"]
    assert {p["sub"] for p in principals} >= {"ms-rivera", "ca-khan", "pr-lopez", "co-patel", "ds-nguyen"}


def test_tampered_and_missing_tokens_are_rejected():
    token = _token("ca-khan")["Authorization"].split(" ", 1)[1]
    tampered = token[:-4] + ("AAAA" if token[-4:] != "AAAA" else "BBBB")
    r = httpx.post(f"{DATA}/v1/temporal-query", headers={"Authorization": f"Bearer {tampered}"},
                   json={"question": "tampered token question", "question_type": "in_network", "member_ref": "M-1001",
                         "provider_ref": "PRV-101", "valid_at": "2025-06-01"}, timeout=10)
    assert r.status_code == 401
    r = httpx.post(f"{DATA}/v1/temporal-query", json={}, timeout=10)
    assert r.status_code == 401


def test_openapi_documents_every_operation_with_summaries_and_responses():
    for base in (CONTROL, DATA):
        spec = httpx.get(f"{base}/openapi.json", timeout=10).json()
        operations = [(m, op) for methods in spec["paths"].values() for m, op in methods.items()
                      if m in {"get", "post", "put", "delete", "patch"}]
        assert len(operations) >= 6
        for method, op in operations:
            assert op.get("summary"), f"{base} {method} has no summary"
            assert op.get("tags"), f"{base} {method} has no tag"
            assert op.get("responses"), f"{base} {method} has no responses"


def test_swagger_pages_are_served():
    assert httpx.get(f"{CONTROL}/docs", timeout=10).status_code == 200
    assert httpx.get(f"{DATA}/docs", timeout=10).status_code == 200


# ----- acceptance: valid time, known as of, corrections -----

def test_historical_valid_time_returns_the_effective_relationship():
    body = _ask_verdict("ca-khan", member_ref="M-1001", provider_ref="PRV-101", valid_at="2025-06-01")
    assert body["verdict"] == "in_network"
    assert [e["fact_id"] for e in body["evidence"]] == ["F-0002", "F-0005"]


def test_known_as_of_reconstructs_prior_system_knowledge():
    before = _ask_verdict("ms-rivera", member_ref="M-1001", provider_ref="PRV-101", valid_at="2025-02-15",
                          known_as_of="2025-02-01T00:00:00Z")
    after = _ask_verdict("ms-rivera", member_ref="M-1001", provider_ref="PRV-101", valid_at="2025-02-15")
    assert before["verdict"] == "in_network"
    assert after["verdict"] == "not_in_network"
    assert before["evidence"][0]["fact_id"] == "F-0001"
    assert before["evidence"][0]["recorded_to"] == "2025-02-10T14:00:00+00:00"


def test_answers_carry_temporal_qualifiers_and_provenance():
    body = _ask_verdict("ca-khan", member_ref="M-1001", provider_ref="PRV-101", valid_at="2025-02-15",
                        known_as_of="2025-02-01T00:00:00Z")
    assert "valid time 2025-02-15" in body["qualifiers"]
    assert "transaction time as known on 2025-02-01" in body["qualifiers"]
    for edge in body["evidence"]:
        assert edge["source_id"] and edge["source_version"] >= 1
        assert edge["valid_from"] and edge["recorded_from"]


def test_retroactive_correction_changes_current_view_not_prior_knowledge(member, ds):
    enrol = httpx.post(f"{CONTROL}/v1/facts", headers=ds, timeout=15, json={
        "subject_id": member["id"], "predicate": "enrolled_in", "object_id": "PLN-GOLD-2025",
        "valid_from": "2025-01-01", "source_id": "EDI-834-ENROLL", "access_scope": f"member:{member['id']}"})
    assert enrol.status_code == 201, enrol.text
    fact_id = enrol.json()["fact_id"]
    time.sleep(1.2)
    known_before_fix = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    time.sleep(1.2)

    before = _ask_verdict("ca-khan", member_ref=member["id"], provider_ref="PRV-101", valid_at="2025-06-01",
                          known_as_of=known_before_fix)
    assert before["verdict"] == "in_network"

    fix = httpx.post(f"{CONTROL}/v1/facts/{fact_id}/correct", headers=ds, timeout=15, json={
        "changes": {"valid_from": "2025-07-01"}, "reason": "Live test: retroactive start date correction"})
    assert fix.status_code == 200, fix.text
    corrected = fix.json()
    assert corrected["supersedes_fact_id"] == fact_id and corrected["status"] == "corrected"

    current = _ask_verdict("ca-khan", member_ref=member["id"], provider_ref="PRV-101", valid_at="2025-06-01")
    assert current["current_verdict"] == "not_in_network"
    still_known = _ask_verdict("ca-khan", member_ref=member["id"], provider_ref="PRV-101", valid_at="2025-06-01",
                               known_as_of=known_before_fix)
    assert still_known["verdict"] == "in_network"

    history = httpx.get(f"{CONTROL}/v1/facts/{fact_id}/history", headers=ds, timeout=10).json()
    assert [v["status"] for v in history["versions"]] == ["asserted", "corrected"]
    assert history["versions"][0]["recorded_to"] is not None
    assert any(e["action"] == "corrected" and e["reason"].startswith("Live test") for e in history["events"])

    # Corrected versions cannot be corrected again through a superseded id.
    again = httpx.post(f"{CONTROL}/v1/facts/{fact_id}/correct", headers=ds, timeout=15, json={
        "changes": {"valid_from": "2025-08-01"}, "reason": "second attempt on a superseded version"})
    assert again.status_code == 409 and again.json()["code"] == "NOT_CURRENT"


def test_retraction_is_visible_and_linked_to_the_superseded_fact(member, ds):
    created = httpx.post(f"{CONTROL}/v1/facts", headers=ds, timeout=15, json={
        "subject_id": member["id"], "predicate": "authorized_for", "object_id": "BEN-PT", "value": "approved",
        "valid_from": "2025-06-01", "source_id": "AUTH-LIVE", "access_scope": f"member:{member['id']}"}).json()
    retracted = httpx.post(f"{CONTROL}/v1/facts/{created['fact_id']}/retract", headers=ds, timeout=15,
                           json={"reason": "Live test: entered in error"})
    assert retracted.status_code == 200, retracted.text
    row = retracted.json()
    assert row["status"] == "retracted" and row["supersedes_fact_id"] == created["fact_id"]
    history = httpx.get(f"{CONTROL}/v1/facts/{created['fact_id']}/history", headers=ds, timeout=10).json()
    assert [v["status"] for v in history["versions"]] == ["asserted", "retracted"]


def test_retracting_a_retracted_fact_is_refused(member, ds):
    created = httpx.post(f"{CONTROL}/v1/facts", headers=ds, timeout=15, json={
        "subject_id": member["id"], "predicate": "authorized_for", "object_id": "BEN-PT", "value": "approved",
        "valid_from": "2025-06-01", "source_id": "AUTH-LIVE", "access_scope": f"member:{member['id']}"}).json()
    httpx.post(f"{CONTROL}/v1/facts/{created['fact_id']}/retract", headers=ds, timeout=15,
               json={"reason": "first retraction"})
    r = httpx.post(f"{CONTROL}/v1/facts/{created['fact_id']}/retract", headers=ds, timeout=15,
                   json={"reason": "second retraction"})
    assert r.status_code == 409


def test_correction_without_a_reason_is_a_validation_error():
    r = httpx.post(f"{CONTROL}/v1/facts/F-0001/correct", headers=_token("ds-nguyen"), timeout=10,
                   json={"changes": {"valid_from": "2025-03-01"}, "reason": "x"})
    assert r.status_code == 422


# ----- acceptance: temporal joins, identity, scope, conflicts -----

def test_temporal_join_rejects_expired_and_not_yet_effective_edges():
    expired = _ask_verdict("ca-khan", member_ref="M-1001", provider_ref="PRV-201", valid_at="2025-06-01")
    assert expired["verdict"] == "not_in_network"
    assert any(r["fact_id"] == "F-0007" and r["reason"] == "expired" for r in expired["rejected"])
    early = _ask_verdict("ca-khan", member_ref="M-1002", provider_ref="PRV-102", valid_at="2026-03-01")
    assert early["verdict"] == "not_in_network"
    assert any(r["fact_id"] == "F-0006" and r["reason"] == "not_yet_effective" for r in early["rejected"])


def test_ambiguous_identity_is_surfaced_not_guessed():
    body = _ask_verdict("ca-khan", member_ref="EDI-834:EDI-DUP-55", provider_ref="PRV-101", valid_at="2025-06-01")
    assert body["verdict"] == "ambiguous"
    assert {c["entity_id"] for c in body["identity"]["member"]["candidates"]} == {"M-1003", "M-1005"}
    assert body["evidence"] == []


def test_member_service_cannot_see_members_outside_its_panel():
    body = _ask_verdict("ms-rivera", member_ref="M-1003", provider_ref="PRV-101", valid_at="2025-05-15")
    assert body["verdict"] == "scope_denied"
    assert body["evidence"] == [] and body["rejected"] == []
    neighbourhood = httpx.get(f"{DATA}/v1/members/M-1003/neighbourhood", params={"valid_at": "2025-05-15"},
                              headers=_token("ms-rivera"), timeout=10)
    assert neighbourhood.status_code == 403


def test_provider_relations_cannot_read_member_facts_or_documents_about_members():
    body = _ask_verdict("pr-lopez", member_ref="M-1001", provider_ref="PRV-101", valid_at="2025-06-01")
    assert body["verdict"] == "scope_denied"
    docs = httpx.get(f"{DATA}/v1/documents", headers=_token("pr-lopez"), timeout=10).json()["documents"]
    assert "MEMBER-NOTICE-M1001" not in {d["doc_id"] for d in docs}
    assert "NET-RULES-V3" in {d["doc_id"] for d in docs}


def test_conflict_is_detected_routed_and_resolved_by_retraction(member, ds):
    gold = httpx.post(f"{CONTROL}/v1/facts", headers=ds, timeout=15, json={
        "subject_id": member["id"], "predicate": "enrolled_in", "object_id": "PLN-GOLD-2025",
        "valid_from": "2025-04-01", "valid_to": "2025-10-01", "source_id": "EDI-834-ENROLL",
        "access_scope": f"member:{member['id']}"}).json()
    silver = httpx.post(f"{CONTROL}/v1/facts", headers=ds, timeout=15, json={
        "subject_id": member["id"], "predicate": "enrolled_in", "object_id": "PLN-SILVER-HMO",
        "valid_from": "2025-06-01", "valid_to": "2026-01-01", "source_id": "EDI-834-ENROLL",
        "access_scope": f"member:{member['id']}"}).json()
    found = httpx.get(f"{CONTROL}/v1/conflicts", params={"member_id": member["id"]}, headers=ds, timeout=10).json()
    assert len(found["conflicts"]) == 1
    assert set(found["conflicts"][0]["fact_ids"]) == {gold["fact_id"], silver["fact_id"]}

    blocked = _ask_verdict("ca-khan", member_ref=member["id"], provider_ref="PRV-101", valid_at="2025-07-15")
    assert blocked["verdict"] == "conflict_unresolved"

    resolved = httpx.post(f"{CONTROL}/v1/conflicts/resolve", headers=ds, timeout=15, json={
        "retract_fact_id": silver["fact_id"], "reason": "Live test: silver record came from a duplicate feed"})
    assert resolved.status_code == 200
    after = httpx.get(f"{CONTROL}/v1/conflicts", params={"member_id": member["id"]}, headers=ds, timeout=10).json()
    assert after["conflicts"] == []


def test_erasure_removes_identifiers_and_keeps_pseudonymous_history(member):
    erase = httpx.post(f"{CONTROL}/v1/members/{member['id']}/erase", headers=_token("co-patel"), timeout=15,
                       json={"reason": "Live test: erasure request"})
    assert erase.status_code == 200, erase.text
    assert erase.json()["outcome"] == "erased"
    body = _ask_verdict("ca-khan", member_ref=member["id"], provider_ref="PRV-101", valid_at="2025-06-01")
    assert body["verdict"] == "erased"
    assert "LIVE" not in body["answer"]
    log = httpx.get(f"{CONTROL}/v1/erasure-requests", headers=_token("co-patel"), timeout=10).json()
    assert any(r["member_id"] == member["id"] and r["outcome"] == "erased" for r in log["requests"])


def test_only_the_right_roles_can_write_erase_or_audit():
    fact = {"subject_id": "M-1001", "predicate": "enrolled_in", "object_id": "PLN-GOLD-2025",
            "valid_from": "2025-01-01", "source_id": "X", "access_scope": "member:M-1001"}
    assert httpx.post(f"{CONTROL}/v1/facts", headers=_token("ca-khan"), json=fact, timeout=10).status_code == 403
    assert httpx.post(f"{CONTROL}/v1/members/M-1001/erase", headers=_token("ds-nguyen"),
                      json={"reason": "not my role"}, timeout=10).status_code == 403
    assert httpx.get(f"{CONTROL}/v1/audit/events", headers=_token("ms-rivera"), timeout=10).status_code == 403
    assert httpx.get(f"{CONTROL}/v1/audit/events", headers=_token("ca-khan"), timeout=10).status_code == 200
    assert httpx.post(f"{DATA}/v1/ingest", headers=_token("ca-khan"), timeout=60).status_code == 403


def test_audit_trail_records_questions_by_hash_only():
    _ask_verdict("ca-khan", member_ref="M-1001", provider_ref="PRV-101", valid_at="2025-06-01",
                 question="Live audit probe question about Northgate")
    events = httpx.get(f"{CONTROL}/v1/audit/events", params={"limit": 50}, headers=_token("ca-khan"), timeout=10).json()
    assert any(e["service"] == "data-plane" and e["action"] == "temporal_query" for e in events["events"])
    assert all(e["question_sha256"] is None or len(e["question_sha256"]) == 64 for e in events["events"])
    assert "Northgate" not in json.dumps(events)


def test_append_only_storage_rejects_direct_update_and_delete():
    if not DATABASE_URL:
        pytest.skip("DATABASE_URL not set for the test runner")
    import psycopg

    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        with pytest.raises(psycopg.Error, match="immutable|append-only|only an open"):
            conn.execute("UPDATE temporal_facts SET value = 'tampered' WHERE fact_id = 'F-0001'")
        with pytest.raises(psycopg.Error, match="append-only"):
            conn.execute("DELETE FROM temporal_facts WHERE fact_id = 'F-0001'")
        with pytest.raises(psycopg.Error, match="append-only"):
            conn.execute("DELETE FROM fact_events")


def test_relational_baseline_agrees_with_graph_on_the_evaluation_set():
    queries = json.loads((FIXTURES / "eval_queries.json").read_text(encoding="utf-8"))["queries"]
    compared = agreed = 0
    for q in queries:
        if q["expected"] in {"scope_denied", "conflict_unresolved"}:
            continue  # the baseline has no conflict check, so only the join logic is compared
        body = {"member_ref": q["member_id"], "question_type": q["type"], "valid_at": q["valid_at"],
                "known_as_of": q["known_as_of"]}
        if q.get("provider_id"):
            body["provider_ref"] = q["provider_id"]
        if q.get("benefit_id"):
            body["benefit_ref"] = q["benefit_id"]
        graph = _ask_verdict(q["principal"], **body, engine="graph")
        relational = _ask_verdict(q["principal"], **body, engine="relational")
        compared += 1
        agreed += graph["verdict"] == relational["verdict"]
    assert compared >= 15
    assert agreed == compared


def test_ingestion_is_idempotent_for_the_five_documents():
    r = httpx.post(f"{DATA}/v1/ingest", headers=_token("ds-nguyen"), timeout=120)
    assert r.status_code == 200
    assert r.json()["ingested"] == {"documents": 5, "chunks": r.json()["ingested"]["chunks"]}
    docs = httpx.get(f"{DATA}/v1/documents", headers=_token("ca-khan"), timeout=10).json()["documents"]
    assert len(docs) == 5

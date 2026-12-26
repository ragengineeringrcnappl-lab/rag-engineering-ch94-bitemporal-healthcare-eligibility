"""Tokens, erasure cryptography, configuration gates, feature flags and document ingestion."""

import time

import pytest

from app.config import Settings, load_settings
from app.feature_flags import load_flags
from app.ingestion.chunking import chunk_text
from app.llm.embeddings import HashingEmbeddings
from app.security import erasure
from app.security.tokens import TokenError, issue_token, verify_token
from tests.helpers import FakeRepo, KEY_SECRET, PEPPER, ingest, make_deps, load_json

SECRET = "test-identity-secret-0123456789abcdef"


def test_token_round_trip_and_expiry_boundary():
    token = issue_token({"sub": "ca-khan", "roles": ["claims_auditor"]}, SECRET, 60, now=1000)
    assert verify_token(token, SECRET, now=1059)["sub"] == "ca-khan"
    with pytest.raises(TokenError, match="expired"):
        verify_token(token, SECRET, now=1060)


def test_tampered_token_is_rejected():
    token = issue_token({"sub": "pr-lopez"}, SECRET, 60, now=1000)
    payload, signature = token.split(".")
    with pytest.raises(TokenError, match="bad signature"):
        verify_token(f"{payload[:-2]}AA.{signature}", SECRET, now=1001)


@pytest.mark.parametrize("junk", ["", "no-dot", "a.b.c"])
def test_malformed_tokens_are_rejected(junk):
    with pytest.raises(TokenError):
        verify_token(junk, SECRET, now=time.time())


def test_member_field_encryption_round_trip_and_erasure_by_key_deletion():
    kek = erasure.kek_from_secret(KEY_SECRET)
    dek = erasure.new_dek()
    token = erasure.encrypt_field("Synthetic Member Alpha", dek)
    assert erasure.decrypt_field(token, dek) == "Synthetic Member Alpha"
    with pytest.raises(erasure.ErasedError):
        erasure.decrypt_field(token, None)  # the key row was deleted during erasure
    wrapped = erasure.wrap_dek(dek, kek)
    assert erasure.unwrap_dek(wrapped, kek) == dek
    with pytest.raises(erasure.ErasedError):
        erasure.unwrap_dek(wrapped, erasure.kek_from_secret("another-kek-secret-0123456789"))


def test_alias_hash_is_keyed_and_normalised():
    a = erasure.alias_hash("EDI-834", "  edi-a-7781 ", PEPPER)
    assert a == erasure.alias_hash("EDI-834", "EDI-A-7781", PEPPER)
    assert a != erasure.alias_hash("EDI-834", "EDI-A-7781", "a-different-pepper-0123456789")
    assert a != erasure.alias_hash("PROVIDER-DIR", "EDI-A-7781", PEPPER)


def test_erasure_removes_identifiers_and_keeps_pseudonymous_history():
    import asyncio

    from app.agents import erasure_agent
    from tests.helpers import principal

    repo = FakeRepo.from_fixtures()
    deps = make_deps(repo=repo)
    result = asyncio.run(erasure_agent.erase_member(deps, principal("co-patel"), "M-1005", "member request"))
    assert result["outcome"] == "erased"
    assert "temporal_facts" in result["kept"]
    assert repo.entity("M-1005")["status"] == "erased"
    assert repo.resolve_alias("EDI-834", "EDI-DUP-55") == [
        e for e in repo.resolve_alias("EDI-834", "EDI-DUP-55") if e["entity_id"] != "M-1005"]


def test_erasure_refused_when_flag_is_off():
    import asyncio

    from app.agents import erasure_agent
    from app.temporal.rules import LedgerError
    from tests.helpers import principal

    deps = make_deps(flags={"crypto_erasure_enabled": False})
    with pytest.raises(LedgerError) as err:
        asyncio.run(erasure_agent.erase_member(deps, principal("co-patel"), "M-1005", "member request"))
    assert err.value.code == "ERASURE_DISABLED"


def test_production_refuses_development_secrets_and_demo_identities():
    base = dict(service_name="x", environment="production", database_url="postgresql://x", identity_secret="change-me",
                key_encryption_secret="k" * 32, alias_pepper="p" * 32, service_secret="s" * 32,
                embedding_model_id="text-embedding-3-large", embedding_dimensions=1536, fixtures_dir="/x",
                ingest_on_start=False, demo_identity_enabled=False, token_ttl_seconds=60)
    with pytest.raises(RuntimeError, match="IDENTITY_SECRET"):
        Settings(**base).validate()
    with pytest.raises(RuntimeError, match="DEMO_IDENTITY_ENABLED"):
        Settings(**{**base, "identity_secret": "i" * 32, "demo_identity_enabled": True}).validate()
    Settings(**{**base, "identity_secret": "i" * 32}).validate()


def test_development_settings_load_with_defaults(monkeypatch):
    for name in ("ENVIRONMENT", "IDENTITY_SECRET", "DEMO_IDENTITY_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    assert load_settings().identity_secret == "change-me"


def test_feature_flags_default_and_environment_override():
    flags = load_flags({})
    assert flags["azure_embeddings_enabled"] is False
    assert flags["graph_engine_enabled"] is True
    overridden = load_flags({"FF_AZURE_EMBEDDINGS_ENABLED": "true", "FF_GRAPH_ENGINE_ENABLED": "off"})
    assert overridden["azure_embeddings_enabled"] is True
    assert overridden["graph_engine_enabled"] is False


def test_chunker_keeps_text_and_respects_size():
    text = " ".join(f"sentence {i} about coverage." for i in range(400))
    chunks = chunk_text(text)
    assert len(chunks) > 1
    assert all(0 < len(c) <= 500 + 60 for c in chunks)
    assert chunk_text("   ") == []


def test_hashing_embedder_is_deterministic_unit_length_and_1536_wide():
    e = HashingEmbeddings(1536)
    v = e.embed_query("physical therapy visits")
    assert len(v) == 1536
    assert abs(sum(x * x for x in v) - 1.0) < 1e-6
    assert v == e.embed_query("physical therapy visits")


def test_ingestion_loads_all_documents_and_is_idempotent():
    deps = make_deps()
    ingest(deps)
    first = {d["doc_id"]: d["chunks"] for d in deps.repo.documents()}
    ingest(deps)
    second = {d["doc_id"]: d["chunks"] for d in deps.repo.documents()}
    assert first == second
    assert set(first) == {d["doc_id"] for d in load_json("benefit_documents.json")["documents"]}
    assert all(n >= 1 for n in first.values())

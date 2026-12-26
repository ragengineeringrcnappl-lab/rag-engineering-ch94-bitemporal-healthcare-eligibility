"""Offline fixtures for unit tests. No database or network access is needed.

FakeRepo mirrors the Repository methods the agents call. It enforces the same document effective-window
and scope rules as the SQL in db/repository.py, so retrieval tests check real behaviour.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from app.bootstrap import load_principals
from app.llm.answerer import ExtractiveAnswerer
from app.llm.embeddings import HashingEmbeddings
from app.runtime import Deps
from app.security.access import Principal
from app.security.erasure import alias_hash
from app.temporal.memory_ledger import MemoryLedger
from app.temporal.seed_ops import replay

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "data" / "fixtures"
PEPPER = "unit-test-pepper-0123456789abcdef"
KEY_SECRET = "unit-test-kek-0123456789abcdef"
IDENTITY_SECRET = "unit-test-identity-0123456789abcdef"


def utc(text: str) -> datetime:
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def load_json(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def principal(sub: str) -> Principal:
    for entry in load_principals(str(FIXTURES)):
        if entry["principal"].sub == sub:
            return entry["principal"]
    raise KeyError(sub)


class FakeRepo:
    def __init__(self) -> None:
        self.entities: dict[str, dict[str, Any]] = {}
        self.aliases: dict[tuple[str, str], list[str]] = {}
        self.docs: list[dict[str, Any]] = []
        self.audit: list[dict[str, Any]] = []
        self.erasures: list[str] = []

    @classmethod
    def from_fixtures(cls) -> "FakeRepo":
        repo = cls()
        data = load_json("entities.json")
        for m in data["members"]:
            repo.add_entity(m["entity_id"], "member", m["name"])
            for system, alias in m.get("aliases", []):
                repo.add_alias(system, alias, m["entity_id"])
        for kind, etype in (("plans", "plan"), ("providers", "provider"), ("benefits", "benefit")):
            for e in data[kind]:
                repo.add_entity(e["entity_id"], etype, e["name"])
                for system, alias in e.get("aliases", []):
                    repo.add_alias(system, alias, e["entity_id"])
        return repo

    # ----- entities and identity -----
    def add_entity(self, entity_id: str, entity_type: str, name: str, tenant_id: str = "health-plan-main") -> None:
        self.entities[entity_id] = {"entity_id": entity_id, "entity_type": entity_type, "display_name": name,
                                    "status": "active", "tenant_id": tenant_id}

    def add_alias(self, source_system: str, alias: str, entity_id: str) -> None:
        key = (source_system, alias_hash(source_system, alias, PEPPER))
        self.aliases.setdefault(key, []).append(entity_id)

    def resolve_alias(self, source_system: str, alias: str) -> list[dict[str, Any]]:
        ids = self.aliases.get((source_system, alias_hash(source_system, alias, PEPPER)), [])
        return [dict(self.entities[i]) for i in sorted(set(ids))]

    def entity(self, entity_id: str) -> dict[str, Any] | None:
        e = self.entities.get(entity_id)
        return dict(e) if e else None

    def erase_member(self, member_id: str, requested_by: str, reason: str, request_id: str) -> str:
        if member_id not in self.entities or self.entities[member_id]["entity_type"] != "member":
            return "refused"
        self.entities[member_id]["status"] = "erased"
        self.entities[member_id]["display_name"] = "[erased member]"
        for key, ids in self.aliases.items():
            self.aliases[key] = [i for i in ids if i != member_id]
        self.erasures.append(member_id)
        return "erased"

    # ----- documents -----
    def upsert_document(self, doc: dict[str, Any], chunks: list[dict[str, Any]]) -> None:
        self.docs = [d for d in self.docs if d["doc_id"] != doc["doc_id"]]
        self.docs.append({**doc, "chunks": chunks})

    def documents(self) -> list[dict[str, Any]]:
        return [{k: v for k, v in d.items() if k != "chunks"} | {"chunks": len(d["chunks"])} for d in self.docs]

    def search_chunks(self, embedding: list[float], scopes: list[str], valid_at: date, k: int) -> list[dict[str, Any]]:
        out = []
        for d in self.docs:
            eff_to = date.fromisoformat(d["effective_to"]) if d.get("effective_to") else None
            eff_from = date.fromisoformat(d["effective_from"])
            if d["access_scope"] not in scopes or not (eff_from <= valid_at and (eff_to is None or valid_at < eff_to)):
                continue
            for c in d["chunks"]:
                score = sum(a * b for a, b in zip(embedding, c["embedding"]))
                out.append({"chunk_id": c["chunk_id"], "doc_id": d["doc_id"], "content": c["content"],
                            "title": d["title"], "version": d["version"], "access_scope": d["access_scope"],
                            "score": score})
        out.sort(key=lambda r: r["score"], reverse=True)
        return out[:k]

    # ----- audit -----
    def record_audit(self, **kwargs: Any) -> None:
        self.audit.append(kwargs)

    def audit_events(self, limit: int = 100) -> list[dict[str, Any]]:
        return list(reversed(self.audit))[:limit]


def seeded_ledger() -> MemoryLedger:
    ledger = MemoryLedger()
    replay(ledger, load_json("ledger_seed.json")["operations"])
    return ledger


def make_deps(ledger: MemoryLedger | None = None, repo: FakeRepo | None = None, *, now: datetime | None = None,
              flags: dict[str, bool] | None = None) -> Deps:
    from app.feature_flags import DEFAULT_FLAGS

    fixed = now or utc("2026-12-26T12:00:00Z")
    return Deps(
        settings=None,
        flags={**DEFAULT_FLAGS, **(flags or {})},
        ledger=ledger or seeded_ledger(),
        repo=repo or FakeRepo.from_fixtures(),
        embedder=HashingEmbeddings(1536),
        answerer=ExtractiveAnswerer(),
        relational=None,
        clock=lambda: fixed,
    )


def ingest(deps: Deps) -> None:
    from app.ingestion.pipeline import ingest_documents

    ingest_documents(str(FIXTURES), deps.embedder, deps.repo)


def ask(deps: Deps, sub: str, **kwargs: Any) -> dict[str, Any]:
    """Runs the LangGraph question workflow offline and returns the final state."""
    import asyncio

    from app.workflows.temporal_query_graph import build_temporal_query_graph

    graph = build_temporal_query_graph(deps)
    now = deps.clock()
    state = {
        "request_id": f"unit-{sub}-{kwargs.get('member_ref')}",
        "principal": principal(sub),
        "question": kwargs.pop("question", "Unit test question about coverage"),
        "question_type": kwargs.pop("question_type", "in_network"),
        "member_ref": kwargs.pop("member_ref"),
        "provider_ref": kwargs.pop("provider_ref", None),
        "benefit_ref": kwargs.pop("benefit_ref", None),
        "valid_at": kwargs.pop("valid_at"),
        "known_as_of": kwargs.pop("known_as_of", now),
        "evaluated_at": now,
        "engine": kwargs.pop("engine", "graph"),
    }
    return asyncio.run(graph.ainvoke(state))

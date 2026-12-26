"""Builds the shared runtime objects for both services: pool, ledger, repository, models and principals."""

from __future__ import annotations

import json
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import Settings
from app.db.pg_ledger import PgLedger
from app.db.relational_baseline import RelationalBaseline
from app.db.repository import Repository
from app.feature_flags import load_flags
from app.llm.answerer import build_answerer
from app.llm.embeddings import build_embedder
from app.runtime import Deps
from app.security.erasure import kek_from_secret
from app.security.access import Principal


def build_pool(database_url: str) -> ConnectionPool:
    return ConnectionPool(database_url, min_size=1, max_size=8, open=True,
                          kwargs={"row_factory": dict_row}, timeout=20)


def build_deps(settings: Settings, pool: ConnectionPool | None = None) -> Deps:
    flags = load_flags()
    pool = pool or build_pool(settings.database_url)
    ledger = PgLedger(pool)
    repo = Repository(pool, kek_from_secret(settings.key_encryption_secret), settings.alias_pepper)
    return Deps(
        settings=settings,
        flags=flags,
        ledger=ledger,
        repo=repo,
        embedder=build_embedder(settings, flags),
        answerer=build_answerer(flags),
        relational=RelationalBaseline(pool, ledger),
    )


def load_principals(fixtures_dir: str) -> list[dict]:
    """Demo principals: [{"principal": Principal, "description": str}]. Local demos only."""
    raw = json.loads((Path(fixtures_dir) / "principals.json").read_text(encoding="utf-8"))
    return [
        {"principal": Principal(sub=p["sub"], name=p["name"], roles=tuple(p["roles"]), scopes=tuple(p["scopes"])),
         "description": p["description"]}
        for p in raw["principals"]
    ]

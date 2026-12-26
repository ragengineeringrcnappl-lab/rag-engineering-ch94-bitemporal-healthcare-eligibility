"""Seeds entities, aliases and the bitemporal ledger from fixtures, once per empty database.

The ledger is seeded by replaying ledger_seed.json through the same PgLedger methods the API uses,
with explicit recorded_at values that reproduce a history. Synthetic data only.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.bootstrap import build_pool
from app.db.pg_ledger import PgLedger
from app.db.repository import Repository
from app.security.erasure import kek_from_secret
from app.temporal.seed_ops import replay


def seed(settings) -> dict:
    pool = build_pool(settings.database_url)
    fixtures = Path(settings.fixtures_dir)
    try:
        with pool.connection() as conn:
            facts = conn.execute("SELECT count(*) AS n FROM temporal_facts").fetchone()["n"]
            if facts:
                # The ledger is never reseeded. Once facts exist, seeding is complete by definition.
                return {"seeded": False, "reason": "ledger already has facts"}
            # No facts yet, so entity tables (not the ledger) can be rebuilt safely after a partial run.
            conn.execute("DELETE FROM entity_aliases")
            conn.execute("DELETE FROM member_keys")
            conn.execute("DELETE FROM entities")

        repo = Repository(pool, kek_from_secret(settings.key_encryption_secret), settings.alias_pepper)
        entities = json.loads((fixtures / "entities.json").read_text(encoding="utf-8"))
        tenant = entities.get("tenant_id", "health-plan-main")
        for m in entities["members"]:
            repo.add_entity(m["entity_id"], "member", m["name"], tenant)
            for system, alias in m.get("aliases", []):
                repo.add_alias(system, alias, m["entity_id"])
        for kind, key in (("plans", "plan"), ("providers", "provider"), ("benefits", "benefit")):
            for e in entities[kind]:
                repo.add_entity(e["entity_id"], key, e["name"], tenant)
                for system, alias in e.get("aliases", []):
                    repo.add_alias(system, alias, e["entity_id"])

        ledger = PgLedger(pool)
        ops = json.loads((fixtures / "ledger_seed.json").read_text(encoding="utf-8"))["operations"]
        replay(ledger, ops)
        return {"seeded": True, "entities": len(entities["members"]) + len(entities["plans"])
                + len(entities["providers"]) + len(entities["benefits"]), "operations": len(ops)}
    finally:
        pool.close()

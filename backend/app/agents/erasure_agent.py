"""Agent 10: governed erasure (compliance officer only).

Crypto-shreds a member's identifiers. Ledger rows, events and audit rows are kept, because they are
the record of past decisions. The erasure request itself is logged with its outcome.
"""

from __future__ import annotations

import asyncio
from uuid import uuid4

from app.security.access import Principal
from app.temporal.rules import LedgerError


async def erase_member(deps, principal: Principal, member_id: str, reason: str) -> dict:
    if not reason.strip():
        raise LedgerError("a reason is required for erasure", "REASON_REQUIRED")
    if not deps.flags.get("crypto_erasure_enabled", False):
        raise LedgerError("crypto-erasure is disabled by feature flag", "ERASURE_DISABLED")
    outcome = await asyncio.to_thread(deps.repo.erase_member, member_id, principal.sub, reason,
                                      f"ER-{uuid4().hex[:12]}")
    return {
        "member_id": member_id,
        "outcome": outcome,
        "kept": ["temporal_facts", "fact_events", "audit_events"],
        "removed": ["member data key", "identifier aliases", "encrypted display name"],
    }

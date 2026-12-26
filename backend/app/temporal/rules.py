"""Ledger rules shared by the in-memory ledger (tests) and the PostgreSQL ledger (runtime).

Keeping the rules here means the unit tests exercise the same decisions the database path makes.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from typing import Any

from app.temporal.model import PREDICATES, REQUIRED_SCOPE, SCOPE_PATTERN, FactRow


class LedgerError(Exception):
    """A business-rule violation. The API maps `code` to an HTTP status."""

    def __init__(self, message: str, code: str = "LEDGER_RULE"):
        super().__init__(message)
        self.code = code


class NotFoundError(LedgerError):
    def __init__(self, message: str):
        super().__init__(message, "NOT_FOUND")


CORRECTABLE_FIELDS = ("object_id", "value", "valid_from", "valid_to", "source_id", "source_version")


def validate_interval(valid_from: date, valid_to: date | None) -> None:
    if valid_to is not None and valid_from >= valid_to:
        raise LedgerError("valid_from must be strictly before valid_to", "INVALID_INTERVAL")


def validate_new_fact(fact: dict[str, Any]) -> None:
    if fact.get("predicate") not in PREDICATES:
        raise LedgerError(f"unknown predicate {fact.get('predicate')!r}", "UNKNOWN_PREDICATE")
    if not fact.get("subject_id") or not fact.get("object_id"):
        raise LedgerError("subject_id and object_id are required", "MISSING_ENTITY")
    validate_interval(fact["valid_from"], fact.get("valid_to"))
    scope = fact.get("access_scope", "")
    if not SCOPE_PATTERN.fullmatch(scope):
        raise LedgerError(f"invalid access_scope {scope!r}", "INVALID_SCOPE")
    required = REQUIRED_SCOPE[fact["predicate"]]
    if required == "member" and scope != f"member:{fact['subject_id']}":
        raise LedgerError("member facts must carry the member's own access scope", "SCOPE_MISMATCH")
    if required != "member" and scope != required:
        raise LedgerError(f"{fact['predicate']} facts must use scope {required!r}", "SCOPE_MISMATCH")


def check_supersedable(target: FactRow | None, recorded_at: datetime) -> FactRow:
    """A correction or retraction may only target the current version of a fact that is not retracted."""
    if target is None:
        raise NotFoundError("fact not found")
    if target.status == "retracted":
        raise LedgerError("a retracted fact cannot be corrected or retracted again", "RETRACTED")
    if target.recorded_to is not None:
        raise LedgerError("target is already superseded; act on the current version", "NOT_CURRENT")
    if recorded_at < target.recorded_from:
        raise LedgerError("recorded_at precedes the target's transaction time", "BACKDATED_TRANSACTION")
    return target


def build_correction(target: FactRow, changes: dict[str, Any], recorded_at: datetime, new_fact_id: str) -> FactRow:
    unknown = set(changes) - set(CORRECTABLE_FIELDS)
    if unknown:
        raise LedgerError(f"fields cannot be corrected: {sorted(unknown)}", "NOT_CORRECTABLE")
    merged = {name: getattr(target, name) for name in CORRECTABLE_FIELDS}
    # Callers send only the fields they change. An explicit None for valid_to means open-ended.
    merged.update(changes)
    validate_interval(merged["valid_from"], merged["valid_to"])
    return FactRow(
        fact_id=new_fact_id,
        subject_id=target.subject_id,
        predicate=target.predicate,
        object_id=merged["object_id"],
        value=merged["value"],
        valid_from=merged["valid_from"],
        valid_to=merged["valid_to"],
        recorded_from=recorded_at,
        recorded_to=None,
        source_id=merged["source_id"],
        source_version=merged["source_version"] if "source_version" in changes else target.source_version + 1,
        status="corrected",
        supersedes_fact_id=target.fact_id,
        access_scope=target.access_scope,
        tenant_id=target.tenant_id,
    )


def build_retraction(target: FactRow, recorded_at: datetime, new_fact_id: str) -> FactRow:
    """A retraction is a new row that repeats the target's content and marks it as no longer in effect."""
    return replace(
        target,
        fact_id=new_fact_id,
        recorded_from=recorded_at,
        recorded_to=None,
        status="retracted",
        supersedes_fact_id=target.fact_id,
        source_version=target.source_version + 1,
    )

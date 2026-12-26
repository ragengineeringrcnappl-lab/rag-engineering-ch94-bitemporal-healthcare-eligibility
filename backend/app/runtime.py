"""Dependency container for the data plane. Built once at startup and passed to every agent.

`ledger` is any object with the ledger read methods (PgLedger or MemoryLedger), `repo` is the
Repository (or a fake in tests), and `clock` returns the evaluation time, so tests are deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Deps:
    settings: Any
    flags: dict[str, bool]
    ledger: Any
    repo: Any
    embedder: Any
    answerer: Any
    relational: Any = None
    clock: Callable[[], datetime] = utc_now

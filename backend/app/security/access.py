"""Access scopes and role gates.

A principal carries roles (what actions it may take) and scopes (which data it may see).
Scopes are strings: "member:<id>", "member:*" (all members, auditors and stewards only),
"network" (provider-to-plan facts) and "benefit-public" (plan benefit facts and documents).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.temporal.model import FactRow

ACTION_ROLES: dict[str, frozenset[str]] = {
    "query": frozenset({"member_service", "claims_auditor", "provider_relations", "data_steward"}),
    "write": frozenset({"data_steward"}),
    "erase": frozenset({"compliance_officer"}),
    "audit": frozenset({"claims_auditor", "compliance_officer"}),
    "ingest": frozenset({"data_steward"}),
}


@dataclass(frozen=True)
class Principal:
    sub: str
    name: str
    roles: tuple[str, ...]
    scopes: tuple[str, ...]

    @classmethod
    def from_claims(cls, claims: dict) -> "Principal":
        return cls(
            sub=str(claims["sub"]),
            name=str(claims.get("name", claims["sub"])),
            roles=tuple(claims.get("roles", [])),
            scopes=tuple(claims.get("scopes", [])),
        )

    def has_role_for(self, action: str) -> bool:
        return bool(ACTION_ROLES[action] & set(self.roles))

    def can_read_scope(self, scope: str) -> bool:
        if scope in self.scopes:
            return True
        return scope.startswith("member:") and "member:*" in self.scopes

    def can_read_member(self, member_id: str) -> bool:
        return self.can_read_scope(f"member:{member_id}")

    def can_read_fact(self, row: FactRow) -> bool:
        return self.can_read_scope(row.access_scope)

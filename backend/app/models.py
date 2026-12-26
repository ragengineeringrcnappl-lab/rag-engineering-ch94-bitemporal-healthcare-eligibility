"""Pydantic v2 request and response models. Field descriptions feed the OpenAPI documents and Swagger."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

QuestionType = Literal["in_network", "benefit_coverage", "authorization"]
Engine = Literal["graph", "relational"]
Predicate = Literal["enrolled_in", "in_network_with", "includes_benefit", "authorized_for"]


class ErrorBody(BaseModel):
    model_config = ConfigDict(json_schema_extra={"example": {"detail": "member is outside your access scope", "code": "SCOPE_DENIED"}})
    detail: str = Field(description="Human-readable reason.")
    code: str = Field(description="Stable machine-readable code, for example NOT_CURRENT or SCOPE_DENIED.")


class LoginIn(BaseModel):
    principal_id: str = Field(description="Demo principal ID from GET /v1/principals, for example ds-nguyen.",
                              examples=["ds-nguyen"])


class TokenOut(BaseModel):
    access_token: str = Field(description="HMAC-signed bearer token. Send as `Authorization: Bearer <token>`.")
    token_type: str = "bearer"
    expires_in: int = Field(description="Seconds until the token expires.")
    principal: dict[str, Any] = Field(description="Principal claims: sub, name, roles, scopes.")


class FactIn(BaseModel):
    subject_id: str = Field(description="Member, plan or provider ID that is the subject of the fact.", examples=["M-1001"])
    predicate: Predicate = Field(description="Relationship type.", examples=["enrolled_in"])
    object_id: str = Field(description="Plan, provider or benefit ID that is the object of the fact.", examples=["PLN-GOLD-2025"])
    value: Optional[str] = Field(None, description="Optional qualifier, for example approved or denied for authorized_for.")
    valid_from: date = Field(description="Valid time start (inclusive), the date the fact became true.")
    valid_to: Optional[date] = Field(None, description="Valid time end (exclusive). Null means open-ended.")
    source_id: str = Field(description="Source feed or document that supports the fact.", examples=["EDI-834-ENROLL"])
    source_version: int = Field(1, ge=1, description="Version of the source record.")
    access_scope: str = Field(description="member:<id>, network or benefit-public. Must match the predicate.", examples=["member:M-1001"])


class CorrectIn(BaseModel):
    changes: dict[str, Any] = Field(
        description="Fields to change. Allowed: object_id, value, valid_from, valid_to, source_id, source_version.",
        examples=[{"valid_from": "2025-03-01"}])
    reason: str = Field(min_length=3, description="Why the correction is being made. Stored in the event log.")


class RetractIn(BaseModel):
    reason: str = Field(min_length=3, description="Why the fact is no longer in effect.")


class ConflictResolveIn(BaseModel):
    retract_fact_id: str = Field(description="The fact the steward rejects. It is retracted, not deleted.")
    reason: str = Field(min_length=3, description="Resolution note stored with the retraction.")


class EraseIn(BaseModel):
    reason: str = Field(min_length=3, description="Legal or policy basis for the erasure request.")


class IdentityIn(BaseModel):
    reference: str = Field(description="Canonical ID (M-1001) or SOURCE:ALIAS (EDI-834:EDI-A-7781).")
    expected_type: Literal["member", "provider", "plan", "benefit"] = "member"


class TemporalQueryIn(BaseModel):
    question: str = Field(min_length=5, description="Natural-language question, stored only as a hash in the audit trail.",
                          examples=["Was Northgate Family Clinic in network for member M-1001 on 2025-06-01?"])
    question_type: QuestionType = Field(description="Which path specification to traverse.")
    member_ref: str = Field(description="Member canonical ID or SOURCE:ALIAS reference.", examples=["M-1001"])
    provider_ref: Optional[str] = Field(None, description="Provider reference, required for in_network.", examples=["PRV-101"])
    benefit_ref: Optional[str] = Field(None, description="Benefit reference, required for benefit_coverage and authorization.", examples=["BEN-PT"])
    valid_at: date = Field(description="Valid time: the service date the question is about.", examples=["2025-06-01"])
    known_as_of: Optional[datetime] = Field(None, description="Transaction time: what the system knew at this instant. Defaults to now.")
    engine: Engine = Field("graph", description="graph runs the temporal graph traversal. relational runs the SQL baseline.")


class TemporalAnswerOut(BaseModel):
    request_id: str
    verdict: str = Field(description="Verdict as known at known_as_of. See the verdict vocabulary in the Knowledge Base.")
    current_verdict: str = Field(description="Verdict using everything recorded now (the current corrected view).")
    answer: str = Field(description="Plain-language answer that states both temporal qualifiers.")
    qualifiers: Optional[str] = Field(None, description="Valid-time and transaction-time qualifiers.")
    valid_at: date
    known_as_of: datetime
    evaluated_at: datetime
    engine: str
    identity: dict[str, Any]
    evidence: list[dict[str, Any]] = Field(description="Edges on the answer path with source, version and both intervals.")
    path: list[list[dict[str, Any]]] = Field(description="Each matched path as a list of edges.")
    rejected: list[dict[str, Any]] = Field(description="Candidate edges that failed the temporal join, with the reason.")
    timeline: list[dict[str, Any]] = Field(description="All versions of the edges on the path, oldest first.")
    graph: dict[str, Any] = Field(description="Nodes and edges for drawing the path.")
    conflicts: list[dict[str, Any]] = Field(description="Overlapping contradictory facts as known at known_as_of.")
    blocking_conflicts: list[dict[str, Any]]
    citations: list[dict[str, Any]] = Field(description="Benefit or network documents used, with versions and scopes.")


class FactOut(BaseModel):
    fact_id: str
    subject_id: str
    predicate: str
    object_id: str
    value: Optional[str]
    valid_from: str
    valid_to: Optional[str]
    recorded_from: str
    recorded_to: Optional[str]
    source_id: str
    source_version: int
    status: str
    supersedes_fact_id: Optional[str]
    access_scope: str
    tenant_id: str


class ConflictOut(BaseModel):
    subject_id: str
    predicate: str
    fact_ids: list[str]
    values: list[str]
    overlap_valid_from: str
    overlap_valid_to: Optional[str]
    kind: str
    route_to: str


class EntityIn(BaseModel):
    entity_id: str = Field(description="New canonical ID, for example M-2001 or PRV-310.", pattern=r"^(M|PRV|PLN|BEN)-[A-Za-z0-9-]+$")
    entity_type: Literal["member", "plan", "provider", "benefit"]
    name: str = Field(min_length=2, description="Display name. Members are encrypted at rest; use synthetic names only.")
    aliases: list[tuple[str, str]] = Field(default_factory=list, description="(source_system, alias) pairs used by identity resolution.")

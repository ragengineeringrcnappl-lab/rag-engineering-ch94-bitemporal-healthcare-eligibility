"""Control plane service (port 8001 in the container, 8106 on the host).

System of record for the bitemporal ledger: asserts facts, records corrections and retractions,
routes conflicts to data stewards, runs governed erasure and exposes the audit trail. Every write is an
append. Nothing is overwritten.
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from typing import Annotated, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import JSONResponse

from app.agents import correction_agent, erasure_agent
from app.bootstrap import build_deps, load_principals
from app.config import load_settings
from app.models import (ConflictResolveIn, CorrectIn, EntityIn, ErrorBody, EraseIn, FactIn, FactOut, LoginIn,
                        RetractIn, TokenOut)
from app.runtime import utc_now
from app.security import access
from app.security.tokens import TokenError, issue_token, verify_token
from app.temporal import rules
from app.temporal.conflicts import detect_conflicts
from app.temporal.model import believed_at, visible

SETTINGS = load_settings()
TAGS = [
    {"name": "Authentication", "description": "Demo sign-in. Replace with OIDC (Microsoft Entra ID) in production."},
    {"name": "Entities", "description": "Members, plans, providers and benefits, and principal directory."},
    {"name": "Facts", "description": "The bitemporal ledger: query as-of, record facts, correct and retract. Append-only."},
    {"name": "Conflicts", "description": "Overlapping contradictory facts routed to the data steward."},
    {"name": "Governance", "description": "Governed erasure (crypto-shredding) and the audit trail."},
    {"name": "Operations", "description": "Health checks."},
]


def _error(status: int, code: str, detail: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"detail": detail, "code": code})


_LEDGER_STATUS = {"NOT_FOUND": 404, "NOT_CURRENT": 409, "RETRACTED": 409, "DUPLICATE": 409,
                  "DB_CONSTRAINT": 409, "BACKDATED_TRANSACTION": 409, "ERASURE_DISABLED": 403}


@asynccontextmanager
async def lifespan(app: FastAPI):
    deps = build_deps(SETTINGS)
    app.state.deps = deps
    app.state.principals = {p["principal"].sub: p for p in load_principals(SETTINGS.fixtures_dir)}
    app.state.started = time.time()
    yield


app = FastAPI(
    title="Healthcare Eligibility Control Plane",
    version="1.0.0",
    summary="Bitemporal fact ledger, corrections, retractions, conflicts, erasure and audit.",
    description=(
        "Records what the system believes about members, plans, providers and benefits on two timelines: "
        "valid time (when it was true) and transaction time (when the system recorded it).\n\n"
        "Corrections and retractions insert a new version and close the superseded version's transaction-time "
        "interval. Old versions are kept. Use `known_as_of` on the query endpoints to reconstruct what was "
        "believed at an earlier time.\n\n"
        "Authenticate with `POST /v1/auth/login`, then send `Authorization: Bearer <token>`."
    ),
    openapi_tags=TAGS,
    lifespan=lifespan,
)


@app.exception_handler(rules.LedgerError)
async def _ledger_error(_: Request, exc: rules.LedgerError):
    status = _LEDGER_STATUS.get(exc.code, 422)
    return JSONResponse(status_code=status, content={"detail": str(exc), "code": exc.code})


@app.exception_handler(TokenError)
async def _token_error(_: Request, exc: TokenError):
    return JSONResponse(status_code=401, content={"detail": "invalid or expired token", "code": "UNAUTHENTICATED"})


@app.exception_handler(StarletteHTTPException)
async def _http_error(_: Request, exc: StarletteHTTPException):
    body = exc.detail if isinstance(exc.detail, dict) else {"detail": str(exc.detail), "code": "HTTP_ERROR"}
    return JSONResponse(status_code=exc.status_code, content=body)


def principal_from(authorization: Optional[str] = Header(None, description="Bearer token from POST /v1/auth/login")) -> access.Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _error(401, "UNAUTHENTICATED", "missing bearer token")
    return access.Principal.from_claims(verify_token(authorization.split(" ", 1)[1], SETTINGS.identity_secret))


Caller = Annotated[access.Principal, Depends(principal_from)]


def _require(caller: access.Principal, action: str) -> None:
    if not caller.has_role_for(action):
        raise _error(403, "SCOPE_DENIED", f"role {', '.join(caller.roles) or 'none'} cannot {action}")


def _audit(caller: access.Principal, action: str, decision: str, *, member_id: Optional[str] = None,
           detail: Optional[dict] = None) -> None:
    app.state.deps.repo.record_audit(
        request_id=f"ctl-{int(time.time() * 1000)}", service="control-plane", principal_id=caller.sub,
        action=action, decision=decision, member_id=member_id, detail=detail or {})


def _parse_recorded(value: Optional[str]) -> datetime:
    return utc_now() if value is None else datetime.fromisoformat(value.replace("Z", "+00:00"))


@app.get("/health", tags=["Operations"], summary="Liveness check",
         description="Returns ok when the process is serving requests.")
def health():
    return {"status": "ok", "service": "control-plane"}


@app.post("/v1/auth/login", tags=["Authentication"], summary="Sign in as a demo principal",
          response_model=TokenOut,
          responses={404: {"model": ErrorBody, "description": "Unknown demo principal."}},
          description="Issues a signed bearer token for one of the demo principals. Demo only: disabled when DEMO_IDENTITY_ENABLED is false.")
def login(body: LoginIn):
    if not SETTINGS.demo_identity_enabled:
        raise _error(403, "DEMO_DISABLED", "demo identities are disabled")
    entry = app.state.principals.get(body.principal_id)
    if entry is None:
        raise _error(404, "NOT_FOUND", "unknown principal")
    p: access.Principal = entry["principal"]
    claims = {"sub": p.sub, "name": p.name, "roles": list(p.roles), "scopes": list(p.scopes)}
    token = issue_token(claims, SETTINGS.identity_secret, SETTINGS.token_ttl_seconds)
    return {"access_token": token, "token_type": "bearer", "expires_in": SETTINGS.token_ttl_seconds,
            "principal": claims}


@app.get("/v1/principals", tags=["Authentication"], summary="Demo principal directory",
         description="Lists the demo principals, their roles and scopes. Used by the UI sign-in selector.")
def principals():
    return {"principals": [{"sub": v["principal"].sub, "name": v["principal"].name,
                            "roles": list(v["principal"].roles), "scopes": list(v["principal"].scopes),
                            "description": v["description"]} for v in app.state.principals.values()]}


@app.get("/v1/entities", tags=["Entities"], summary="List entities",
         description="Members (names decrypted only while the member key exists), plans, providers and benefits.")
def entities(caller: Caller, entity_type: Optional[str] = Query(None, pattern="^(member|plan|provider|benefit)$")):
    rows = app.state.deps.repo.list_entities(entity_type)
    if entity_type == "member" or entity_type is None:
        rows = [r for r in rows if r["entity_type"] != "member" or caller.can_read_member(r["entity_id"])]
    return {"entities": rows}


@app.post("/v1/entities", tags=["Entities"], summary="Register an entity and its source aliases", status_code=201,
          responses={403: {"model": ErrorBody}, 409: {"model": ErrorBody}},
          description="Adds a member, plan, provider or benefit with its identity aliases. Member names are encrypted with a new per-member key. Requires data_steward.")
def create_entity(body: EntityIn, caller: Caller):
    _require(caller, "write")
    repo = app.state.deps.repo
    if repo.entity(body.entity_id) is not None:
        raise _error(409, "DUPLICATE", "entity already exists")
    repo.add_entity(body.entity_id, body.entity_type, body.name)
    for system, alias in body.aliases:
        repo.add_alias(system, alias, body.entity_id)
    _audit(caller, "create_entity", "allow", member_id=body.entity_id, detail={"type": body.entity_type})
    return {"entity_id": body.entity_id, "entity_type": body.entity_type, "aliases": len(body.aliases)}


@app.get("/v1/facts", tags=["Facts"], summary="Query facts as of a valid time and a known time",
         response_model=dict,
         description=("Returns the rows visible at valid_at (service date) and known_as_of (transaction time). "
                      "Omit known_as_of for the current view. Rows the caller cannot read are excluded."))
def list_facts(caller: Caller,
               subject_id: Optional[str] = Query(None, description="Subject entity ID."),
               predicate: Optional[str] = Query(None, description="Predicate filter."),
               valid_at: Optional[date] = Query(None, description="Valid time. Omit for all valid times."),
               known_as_of: Optional[str] = Query(None, description="Transaction time, ISO 8601. Omit for now.")):
    deps = app.state.deps
    if subject_id:
        rows = deps.ledger.fetch_subject(subject_id)
    else:
        rows = deps.ledger.fetch_believed(_parse_recorded(known_as_of))
    k = _parse_recorded(known_as_of)
    out = []
    for r in rows:
        if predicate and r.predicate != predicate:
            continue
        if not caller.can_read_fact(r):
            continue
        if valid_at is not None and not visible(r, valid_at, k):
            continue
        if valid_at is None and not believed_at(r, k):
            continue
        out.append(r.to_dict())
    return {"facts": out, "valid_at": valid_at.isoformat() if valid_at else None, "known_as_of": k.isoformat()}


@app.get("/v1/facts/{fact_id}", tags=["Facts"], summary="Get one fact version", response_model=FactOut,
         responses={404: {"model": ErrorBody}, 403: {"model": ErrorBody}})
def get_fact(caller: Caller, fact_id: str = Path(..., description="Fact ID, for example F-0002.")):
    row = app.state.deps.ledger.get(fact_id)
    if row is None:
        raise _error(404, "NOT_FOUND", "fact not found")
    if not caller.can_read_fact(row):
        raise _error(403, "SCOPE_DENIED", "fact is outside your access scope")
    return row.to_dict()


@app.get("/v1/facts/{fact_id}/history", tags=["Facts"], summary="Every version of a fact, oldest first",
         description="All rows linked by supersedes_fact_id to this fact, including the retraction and correction rows and their events.",
         responses={404: {"model": ErrorBody}})
def fact_history(caller: Caller, fact_id: str = Path(..., description="Any version of the fact.")):
    deps = app.state.deps
    versions = [v for v in deps.ledger.history(fact_id) if caller.can_read_fact(v)]
    if not versions:
        raise _error(404, "NOT_FOUND", "fact not found or outside your access scope")
    return {"fact_id": fact_id, "versions": [v.to_dict() for v in versions],
            "events": deps.ledger.events(fact_id=fact_id)}


@app.post("/v1/facts", tags=["Facts"], summary="Record a new fact", response_model=FactOut, status_code=201,
          responses={403: {"model": ErrorBody}, 422: {"model": ErrorBody, "description": "Rule violation."}},
          description="Adds a fact with transaction time now. Overlapping contradictions are accepted and routed to conflict review, not blocked. Requires the data_steward role.")
async def create_fact(body: FactIn, caller: Caller):
    _require(caller, "write")
    deps = app.state.deps
    row = await correction_agent.assert_fact(deps, caller, body.model_dump(), utc_now())
    _audit(caller, "assert_fact", "allow", member_id=row["subject_id"], detail={"fact_id": row["fact_id"]})
    return row


@app.post("/v1/facts/{fact_id}/correct", tags=["Facts"], summary="Correct a fact (retroactive or value change)",
          response_model=FactOut,
          responses={404: {"model": ErrorBody}, 409: {"model": ErrorBody, "description": "Target is not current or is retracted."},
                     422: {"model": ErrorBody, "description": "Invalid interval or field."}},
          description="Inserts a corrected version that supersedes the target, and closes the target's transaction-time interval at now. Earlier answers that used the old version remain reconstructable with known_as_of. Requires data_steward.")
async def correct(body: CorrectIn, caller: Caller, fact_id: str = Path(...)):
    _require(caller, "write")
    deps = app.state.deps
    row = await correction_agent.correct_fact(deps, caller, fact_id, body.changes, body.reason, utc_now())
    _audit(caller, "correct_fact", "allow", member_id=row["subject_id"],
           detail={"fact_id": row["fact_id"], "supersedes": fact_id})
    return row


@app.post("/v1/facts/{fact_id}/retract", tags=["Facts"], summary="Retract a fact",
          response_model=FactOut,
          responses={404: {"model": ErrorBody}, 409: {"model": ErrorBody}},
          description="Records a retraction row that links to the retracted fact and marks it no longer in effect. The original stays in the history. Requires data_steward.")
async def retract(body: RetractIn, caller: Caller, fact_id: str = Path(...)):
    _require(caller, "write")
    row = await correction_agent.retract_fact(app.state.deps, caller, fact_id, body.reason, utc_now())
    _audit(caller, "retract_fact", "allow", member_id=row["subject_id"],
           detail={"fact_id": row["fact_id"], "retracts": fact_id})
    return row


@app.get("/v1/conflicts", tags=["Conflicts"], summary="Open conflicts for a member",
         response_model=dict,
         responses={403: {"model": ErrorBody}},
         description="Derived from the ledger: overlapping contradictory facts for functional predicates, as known at known_as_of. Disappears once one side is retracted.")
def conflicts(caller: Caller, member_id: str = Query(..., description="Member ID."),
              known_as_of: Optional[str] = Query(None, description="Transaction time, ISO 8601. Omit for now.")):
    if not caller.can_read_member(member_id):
        raise _error(403, "SCOPE_DENIED", "member is outside your access scope")
    k = _parse_recorded(known_as_of)
    rows = [r for r in app.state.deps.ledger.fetch_subject(member_id) if caller.can_read_fact(r)]
    found = detect_conflicts(rows, k)
    return {"member_id": member_id, "known_as_of": k.isoformat(), "conflicts": found}


@app.post("/v1/conflicts/resolve", tags=["Conflicts"], summary="Resolve a conflict by retracting one side",
          response_model=FactOut,
          responses={409: {"model": ErrorBody}},
          description="The steward names the fact to reject. It is retracted with a reason. The winning fact is not changed. Requires data_steward.")
async def resolve_conflict(body: ConflictResolveIn, caller: Caller):
    _require(caller, "write")
    row = await correction_agent.retract_fact(app.state.deps, caller, body.retract_fact_id, body.reason, utc_now())
    _audit(caller, "resolve_conflict", "allow", member_id=row["subject_id"],
           detail={"retracted": body.retract_fact_id, "retraction_fact": row["fact_id"]})
    return row


@app.post("/v1/members/{member_id}/erase", tags=["Governance"], summary="Governed erasure of a member's identifiers",
          responses={403: {"model": ErrorBody}, 422: {"model": ErrorBody}},
          description=("Crypto-shreds the member's key, aliases and encrypted name. Ledger rows and audit rows are kept "
                       "with the pseudonymous member ID. Requires compliance_officer. A reason is mandatory."))
async def erase(body: EraseIn, caller: Caller, member_id: str = Path(...)):
    _require(caller, "erase")
    result = await erasure_agent.erase_member(app.state.deps, caller, member_id, body.reason)
    _audit(caller, "erase_member", "allow", member_id=member_id, detail={"outcome": result["outcome"]})
    return result


@app.get("/v1/erasure-requests", tags=["Governance"], summary="Erasure requests log",
         description="Every erasure request and its outcome. Requires compliance_officer.",
         responses={403: {"model": ErrorBody}})
def erasure_requests(caller: Caller, limit: int = Query(100, ge=1, le=500)):
    _require(caller, "erase")
    return {"requests": app.state.deps.repo.erasure_log(limit)}


@app.get("/v1/audit/events", tags=["Governance"], summary="Audit trail",
         description="Most recent audit events from both services. Stores question hashes, never question text. Requires claims_auditor or compliance_officer.",
         responses={403: {"model": ErrorBody}})
def audit_events(caller: Caller, limit: int = Query(100, ge=1, le=500)):
    _require(caller, "audit")
    return {"events": app.state.deps.repo.audit_events(limit)}


@app.get("/v1/fact-events", tags=["Governance"], summary="Fact event log",
         description="Who asserted, corrected or retracted which fact, when and why. Requires claims_auditor or compliance_officer.",
         responses={403: {"model": ErrorBody}})
def fact_events(caller: Caller, limit: int = Query(200, ge=1, le=1000)):
    _require(caller, "audit")
    return {"events": app.state.deps.ledger.events(limit=limit)}

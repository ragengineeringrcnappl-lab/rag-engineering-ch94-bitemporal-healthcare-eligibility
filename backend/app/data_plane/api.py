"""Data plane service (port 8000 in the container, 8107 on the host).

Answers temporal coverage questions through the LangGraph workflow, serves the member neighbourhood
as known at a given time, and runs document ingestion. Reads the ledger; writes only documents.
"""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Optional
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import JSONResponse

from app.agents import identity_agent, ingestion_agent
from app.bootstrap import build_deps
from app.config import load_settings
from app.ingestion.pipeline import ingest_documents
from app.models import ErrorBody, TemporalAnswerOut, TemporalQueryIn
from app.runtime import utc_now
from app.security import access
from app.security.tokens import TokenError, verify_token
from app.temporal.model import believed_at, visible
from app.workflows.temporal_query_graph import build_temporal_query_graph

SETTINGS = load_settings()
TAGS = [
    {"name": "Coverage questions", "description": "Ask temporal questions. The LangGraph workflow runs identity, scope, graph traversal, conflicts, retrieval, answer, provenance and audit."},
    {"name": "Identity", "description": "Resolve member, provider, plan and benefit references. Ambiguous references are reported, not guessed."},
    {"name": "Member graph", "description": "The member's temporal neighbourhood as known at a given time."},
    {"name": "Documents", "description": "Benefit and network documents indexed in pgvector with effective windows."},
    {"name": "Operations", "description": "Health and status."},
]


def _error(status: int, code: str, detail: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"detail": detail, "code": code})


@asynccontextmanager
async def lifespan(app: FastAPI):
    deps = build_deps(SETTINGS)
    app.state.deps = deps
    app.state.graph = build_temporal_query_graph(deps)
    app.state.started = time.time()
    if SETTINGS.ingest_on_start:
        await asyncio.to_thread(ingest_documents, SETTINGS.fixtures_dir, deps.embedder, deps.repo)
    yield


app = FastAPI(
    title="Healthcare Eligibility Data Plane",
    version="1.0.0",
    summary="Temporal coverage questions, member neighbourhoods and document retrieval.",
    description=(
        "Answers eligibility questions with two timelines: valid time (the service date) and transaction time "
        "(what the system knew at a given instant). Every answer carries both qualifiers, the evidence path, "
        "rejected edges with reasons, and the document citations.\n\n"
        "Authenticate by sending `Authorization: Bearer <token>` from the control service's `/v1/auth/login`."
    ),
    openapi_tags=TAGS,
    lifespan=lifespan,
)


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
    claims = verify_token(authorization.split(" ", 1)[1], SETTINGS.identity_secret)
    return access.Principal.from_claims(claims)


Caller = Annotated[access.Principal, Depends(principal_from)]


@app.get("/health", tags=["Operations"], summary="Liveness check",
         description="Returns ok when the process is serving requests.", responses={})
def health():
    return {"status": "ok", "service": "data-plane"}


@app.get("/v1/status", tags=["Operations"], summary="Ledger and index counts",
         description="Counts of facts, entities and documents plus the active feature flags.")
def status():
    deps = app.state.deps
    with deps.repo.pool.connection() as conn:
        facts = conn.execute("SELECT count(*) AS n FROM temporal_facts").fetchone()["n"]
        entities = conn.execute("SELECT count(*) AS n FROM entities").fetchone()["n"]
    return {"facts": facts, "entities": entities, "documents": len(deps.repo.documents()),
            "flags": deps.flags, "embedding_model": getattr(deps.embedder, "model_id", type(deps.embedder).__name__)}


@app.post(
    "/v1/temporal-query",
    tags=["Coverage questions"],
    summary="Ask a temporal coverage question",
    response_model=TemporalAnswerOut,
    responses={
        401: {"model": ErrorBody, "description": "Missing or invalid bearer token."},
        422: {"model": ErrorBody, "description": "Request is missing a required reference for the question type."},
    },
    description=(
        "Runs the LangGraph workflow. valid_at is the service date. known_as_of is the transaction-time instant "
        "(default now). The verdict as known at known_as_of is returned with the current corrected verdict. "
        "Out-of-scope members return verdict scope_denied with no evidence. Ambiguous references return "
        "verdict ambiguous with no guess."
    ),
)
async def temporal_query(body: TemporalQueryIn, caller: Caller):
    deps = app.state.deps
    if body.question_type in {"in_network"} and not body.provider_ref:
        raise _error(422, "MISSING_REFERENCE", "provider_ref is required for in_network")
    if body.question_type in {"benefit_coverage", "authorization"} and not body.benefit_ref:
        raise _error(422, "MISSING_REFERENCE", "benefit_ref is required for this question type")
    if body.engine == "graph" and not deps.flags["graph_engine_enabled"]:
        raise _error(422, "ENGINE_DISABLED", "graph engine is disabled by feature flag; use engine=relational")
    if not caller.has_role_for("query"):
        raise _error(403, "SCOPE_DENIED", "your role cannot ask coverage questions")

    now = utc_now()
    known = body.known_as_of or now
    if known.tzinfo is None:
        known = known.replace(tzinfo=timezone.utc)
    request_id = f"req-{uuid4().hex[:12]}"
    state = {
        "request_id": request_id, "principal": caller, "question": body.question,
        "question_type": body.question_type, "member_ref": body.member_ref,
        "provider_ref": body.provider_ref, "benefit_ref": body.benefit_ref,
        "valid_at": body.valid_at, "known_as_of": known, "evaluated_at": now, "engine": body.engine,
    }
    final = await app.state.graph.ainvoke(state)
    return _answer_payload(final, request_id, body, known, now)


def _answer_payload(final: dict, request_id: str, body: TemporalQueryIn, known: datetime, now: datetime) -> dict:
    identity_info = final.get("identity", {})
    return {
        "request_id": request_id,
        "verdict": final.get("verdict", "not_found"),
        "current_verdict": final.get("current_verdict", final.get("verdict", "not_found")),
        "answer": final.get("answer", ""),
        "qualifiers": final.get("qualifiers"),
        "valid_at": body.valid_at,
        "known_as_of": known,
        "evaluated_at": now,
        "engine": body.engine,
        "identity": identity_info,
        "evidence": final.get("evidence", []),
        "path": final.get("path", []),
        "rejected": final.get("rejected", []),
        "timeline": final.get("timeline", []),
        "graph": final.get("graph", {"nodes": [], "edges": []}),
        "conflicts": final.get("conflicts", []),
        "blocking_conflicts": final.get("blocking_conflicts", []),
        "citations": final.get("citations", []),
    }


@app.post(
    "/v1/identity/resolve",
    tags=["Identity"],
    summary="Resolve a reference to one entity",
    description="Returns resolved, not_found, ambiguous or erased. Ambiguous matches list every candidate ID and are never chosen automatically.",
)
def resolve(caller: Caller,
            reference: str = Query(..., description="Canonical ID or SOURCE:ALIAS"),
            expected_type: str = Query("member", pattern="^(member|provider|plan|benefit)$")):
    if not caller.has_role_for("query"):
        raise _error(403, "SCOPE_DENIED", "your role cannot resolve identities")
    status, candidates = identity_agent._resolve(reference, expected_type, app.state.deps)
    if expected_type == "member" and status == "resolved" and not caller.can_read_member(candidates[0]["entity_id"]):
        return {"status": "scope_denied", "candidates": []}
    return {"status": status, "candidates": candidates}


@app.get(
    "/v1/members/{member_id}/neighbourhood",
    tags=["Member graph"],
    summary="Member's temporal neighbourhood as known at a time",
    description="Lists the member's facts that are visible at valid_at and known_as_of, with the rejection reason for every fact that is not. Only facts the caller may read are returned. Other members are never included.",
    responses={403: {"model": ErrorBody}, 404: {"model": ErrorBody}},
)
def neighbourhood(member_id: str, caller: Caller,
                  valid_at: str = Query(..., description="Valid time (YYYY-MM-DD)."),
                  known_as_of: Optional[str] = Query(None, description="Transaction time (ISO 8601). Defaults to now.")):
    if not caller.can_read_member(member_id):
        raise _error(403, "SCOPE_DENIED", "member is outside your access scope")
    from datetime import date as _date
    v = _date.fromisoformat(valid_at)
    k = datetime.fromisoformat(known_as_of.replace("Z", "+00:00")) if known_as_of else utc_now()
    if k.tzinfo is None:
        k = k.replace(tzinfo=timezone.utc)
    deps = app.state.deps
    rows = [r for r in deps.ledger.fetch_subject(member_id) if caller.can_read_fact(r)]
    out = []
    for r in rows:
        if not believed_at(r, k):
            continue
        out.append({**r.to_dict(), "visible_at_valid_time": visible(r, v, k)})
    if not out and not deps.repo.entity(member_id):
        raise _error(404, "NOT_FOUND", "member not found")
    return {"member_id": member_id, "valid_at": v.isoformat(), "known_as_of": k.isoformat(), "facts": out}


@app.get("/v1/documents", tags=["Documents"], summary="List indexed documents",
         description="Documents with their effective windows, access scopes, content hash and chunk count.")
def documents(caller: Caller):
    return {"documents": [d for d in app.state.deps.repo.documents()
                          if caller.can_read_scope(d["access_scope"])]}


@app.post("/v1/ingest", tags=["Documents"], summary="Re-run document ingestion",
          description="Chunks, embeds and upserts the benefit and network documents. Requires the data_steward role.",
          responses={403: {"model": ErrorBody}})
async def ingest(caller: Caller):
    if not caller.has_role_for("ingest"):
        raise _error(403, "SCOPE_DENIED", "only data stewards can run ingestion")
    deps = app.state.deps
    stats = await ingestion_agent.run({}, deps)
    return {"ingested": stats, "embedding_model": getattr(deps.embedder, "model_id", type(deps.embedder).__name__)}

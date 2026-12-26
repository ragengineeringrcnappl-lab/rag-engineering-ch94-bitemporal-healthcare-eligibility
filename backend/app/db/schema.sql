-- Chapter 94 schema. Idempotent: safe to run on every deployment (python -m app.db.migrate).
-- Append-only tables (temporal_facts, fact_events, audit_events, erasure_requests) are guarded by triggers.

CREATE EXTENSION IF NOT EXISTS vector;

-- Graph nodes. Members hold encrypted names; other entities hold public synthetic labels.
CREATE TABLE IF NOT EXISTS entities (
    entity_id       TEXT PRIMARY KEY,
    entity_type     TEXT NOT NULL CHECK (entity_type IN ('member', 'plan', 'provider', 'benefit')),
    display_name    TEXT,                       -- non-members only (synthetic labels)
    display_name_enc TEXT,                      -- members only: Fernet ciphertext under the member DEK
    status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'erased')),
    tenant_id       TEXT NOT NULL DEFAULT 'health-plan-main'
);

-- Keys for member identifiers. Deleting a row is the crypto-erasure step.
CREATE TABLE IF NOT EXISTS member_keys (
    member_id   TEXT PRIMARY KEY REFERENCES entities(entity_id),
    wrapped_dek TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Identity resolution. alias_hash is a keyed hash, so the source alias is not stored in clear.
CREATE TABLE IF NOT EXISTS entity_aliases (
    source_system TEXT NOT NULL,
    alias_hash    TEXT NOT NULL,
    alias_enc     TEXT,                         -- members only, encrypted; removed on erasure
    entity_id     TEXT NOT NULL REFERENCES entities(entity_id),
    PRIMARY KEY (source_system, alias_hash, entity_id)
);
CREATE INDEX IF NOT EXISTS entity_aliases_hash_idx ON entity_aliases (alias_hash);

-- The bitemporal fact ledger. One row per version. Rows are never overwritten.
CREATE TABLE IF NOT EXISTS temporal_facts (
    fact_id             TEXT PRIMARY KEY,
    subject_id          TEXT NOT NULL REFERENCES entities(entity_id),
    predicate           TEXT NOT NULL CHECK (predicate IN ('enrolled_in', 'in_network_with', 'includes_benefit', 'authorized_for')),
    object_id           TEXT NOT NULL REFERENCES entities(entity_id),
    value               TEXT,
    valid_from          DATE NOT NULL,          -- valid time, [valid_from, valid_to)
    valid_to            DATE,
    recorded_from       TIMESTAMPTZ NOT NULL,   -- transaction time, [recorded_from, recorded_to)
    recorded_to         TIMESTAMPTZ,
    source_id           TEXT NOT NULL,
    source_version      INTEGER NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('asserted', 'corrected', 'retracted')),
    supersedes_fact_id  TEXT REFERENCES temporal_facts(fact_id),
    access_scope        TEXT NOT NULL,
    tenant_id           TEXT NOT NULL,
    CHECK (valid_to IS NULL OR valid_from < valid_to),
    CHECK (recorded_to IS NULL OR recorded_from < recorded_to)
);
CREATE INDEX IF NOT EXISTS temporal_facts_out_idx ON temporal_facts (subject_id, predicate);
CREATE INDEX IF NOT EXISTS temporal_facts_in_idx ON temporal_facts (object_id, predicate);

CREATE OR REPLACE FUNCTION guard_temporal_facts() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'temporal_facts is append-only: DELETE is not allowed';
    END IF;
    -- The only permitted UPDATE closes an open transaction-time interval, once, and changes nothing else.
    IF OLD.recorded_to IS NOT NULL OR NEW.recorded_to IS NULL THEN
        RAISE EXCEPTION 'temporal_facts: only an open recorded_to may be closed, once';
    END IF;
    IF (NEW.subject_id, NEW.predicate, NEW.object_id, NEW.value, NEW.valid_from, NEW.valid_to,
        NEW.recorded_from, NEW.source_id, NEW.source_version, NEW.status, NEW.supersedes_fact_id,
        NEW.access_scope, NEW.tenant_id)
       IS DISTINCT FROM
       (OLD.subject_id, OLD.predicate, OLD.object_id, OLD.value, OLD.valid_from, OLD.valid_to,
        OLD.recorded_from, OLD.source_id, OLD.source_version, OLD.status, OLD.supersedes_fact_id,
        OLD.access_scope, OLD.tenant_id) THEN
        RAISE EXCEPTION 'temporal_facts: content of a recorded fact is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS temporal_facts_guard ON temporal_facts;
CREATE TRIGGER temporal_facts_guard BEFORE UPDATE OR DELETE ON temporal_facts
    FOR EACH ROW EXECUTE FUNCTION guard_temporal_facts();

-- Who did what to which fact, and when the system recorded it. Append-only.
CREATE TABLE IF NOT EXISTS fact_events (
    event_id         BIGSERIAL PRIMARY KEY,
    fact_id          TEXT NOT NULL,
    action           TEXT NOT NULL CHECK (action IN ('asserted', 'corrected', 'retracted')),
    related_fact_id  TEXT,
    actor            TEXT NOT NULL,
    reason           TEXT,
    recorded_at      TIMESTAMPTZ NOT NULL
);

-- Regulated documents (benefit summaries, network rules) with their own effective windows.
CREATE TABLE IF NOT EXISTS documents (
    doc_id          TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    version         INTEGER NOT NULL,
    effective_from  DATE NOT NULL,
    effective_to    DATE,
    access_scope    TEXT NOT NULL,
    sha256          TEXT NOT NULL,
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id        TEXT PRIMARY KEY,
    doc_id          TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    chunk_index     INTEGER NOT NULL,
    content         TEXT NOT NULL,
    embedding       vector(1536) NOT NULL,
    embedding_model TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);

-- Every question, allowed or denied. Stores only a hash of the question text.
CREATE TABLE IF NOT EXISTS audit_events (
    event_id         BIGSERIAL PRIMARY KEY,
    event_time       TIMESTAMPTZ NOT NULL DEFAULT now(),
    request_id       TEXT NOT NULL,
    service          TEXT NOT NULL,
    principal_id     TEXT,
    action           TEXT NOT NULL,
    decision         TEXT NOT NULL,
    verdict          TEXT,
    member_id        TEXT,
    valid_at         DATE,
    known_as_of      TIMESTAMPTZ,
    question_sha256  TEXT,
    detail           JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS erasure_requests (
    request_id    TEXT PRIMARY KEY,
    member_id     TEXT NOT NULL,
    requested_by  TEXT NOT NULL,
    reason        TEXT NOT NULL,
    outcome       TEXT NOT NULL CHECK (outcome IN ('erased', 'refused')),
    requested_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION guard_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS fact_events_guard ON fact_events;
CREATE TRIGGER fact_events_guard BEFORE UPDATE OR DELETE ON fact_events
    FOR EACH ROW EXECUTE FUNCTION guard_append_only();
DROP TRIGGER IF EXISTS audit_events_guard ON audit_events;
CREATE TRIGGER audit_events_guard BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION guard_append_only();
DROP TRIGGER IF EXISTS erasure_requests_guard ON erasure_requests;
CREATE TRIGGER erasure_requests_guard BEFORE UPDATE OR DELETE ON erasure_requests
    FOR EACH ROW EXECUTE FUNCTION guard_append_only();

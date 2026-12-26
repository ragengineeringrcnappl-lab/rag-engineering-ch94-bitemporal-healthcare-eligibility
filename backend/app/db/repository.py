"""Non-ledger tables: entities, identity aliases, member keys, documents, chunks, audit, erasure."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from psycopg.types.json import Jsonb

from app.security import erasure


def _vector(values: list[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"


class Repository:
    def __init__(self, pool, kek, alias_pepper: str):
        self.pool = pool
        self.kek = kek
        self.pepper = alias_pepper

    # ----- entities and identity -----
    def add_entity(self, entity_id: str, entity_type: str, name: str, tenant_id: str = "health-plan-main") -> None:
        with self.pool.connection() as conn, conn.transaction():
            if entity_type == "member":
                dek = erasure.new_dek()
                conn.execute("INSERT INTO entities (entity_id, entity_type, display_name_enc, tenant_id) "
                             "VALUES (%s,'member',%s,%s) ON CONFLICT (entity_id) DO NOTHING",
                             (entity_id, erasure.encrypt_field(name, dek), tenant_id))
                conn.execute("INSERT INTO member_keys (member_id, wrapped_dek) VALUES (%s,%s) "
                             "ON CONFLICT (member_id) DO NOTHING",
                             (entity_id, erasure.wrap_dek(dek, self.kek)))
            else:
                conn.execute("INSERT INTO entities (entity_id, entity_type, display_name, tenant_id) "
                             "VALUES (%s,%s,%s,%s) ON CONFLICT (entity_id) DO NOTHING",
                             (entity_id, entity_type, name, tenant_id))

    def add_alias(self, source_system: str, alias: str, entity_id: str) -> None:
        h = erasure.alias_hash(source_system, alias, self.pepper)
        with self.pool.connection() as conn, conn.transaction():
            alias_enc = None
            entity = conn.execute("SELECT entity_type FROM entities WHERE entity_id = %s", (entity_id,)).fetchone()
            if entity and entity["entity_type"] == "member":
                dek = self._member_dek(conn, entity_id)
                alias_enc = erasure.encrypt_field(alias, dek)
            conn.execute("INSERT INTO entity_aliases (source_system, alias_hash, alias_enc, entity_id) "
                         "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                         (source_system, h, alias_enc, entity_id))

    def _member_dek(self, conn, member_id: str) -> str:
        row = conn.execute("SELECT wrapped_dek FROM member_keys WHERE member_id = %s", (member_id,)).fetchone()
        if row is None:
            raise erasure.ErasedError("member erased")
        return erasure.unwrap_dek(row["wrapped_dek"], self.kek)

    def resolve_alias(self, source_system: str, alias: str) -> list[dict[str, Any]]:
        h = erasure.alias_hash(source_system, alias, self.pepper)
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT e.entity_id, e.entity_type, e.status, e.display_name
                   FROM entity_aliases a JOIN entities e ON e.entity_id = a.entity_id
                   WHERE a.source_system = %s AND a.alias_hash = %s ORDER BY e.entity_id""",
                (source_system, h),
            ).fetchall()
        return [{"entity_id": r["entity_id"], "entity_type": r["entity_type"], "status": r["status"],
                 "display_name": None} for r in rows]

    def entity(self, entity_id: str) -> dict[str, Any] | None:
        with self.pool.connection() as conn:
            row = conn.execute("SELECT entity_id, entity_type, display_name, display_name_enc, status, tenant_id "
                               "FROM entities WHERE entity_id = %s", (entity_id,)).fetchone()
        if row is None:
            return None
        return {"entity_id": row["entity_id"], "entity_type": row["entity_type"], "display_name": self.label(row),
                "status": row["status"], "tenant_id": row["tenant_id"]}

    def label(self, row: dict[str, Any]) -> str:
        """Display label. Member names are decrypted only while the member's key still exists."""
        if row["display_name"] is not None:
            return row["display_name"]
        return self._decrypt_name(row["entity_id"], row["display_name_enc"])

    def _decrypt_name(self, member_id: str, token: str | None) -> str:
        if token is None:
            return "[erased member]"
        with self.pool.connection() as conn:
            try:
                dek = self._member_dek(conn, member_id)
                return erasure.decrypt_field(token, dek)
            except erasure.ErasedError:
                return "[erased member]"

    def list_entities(self, entity_type: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT entity_id, entity_type, display_name, display_name_enc, status, tenant_id FROM entities"
        params: tuple = ()
        if entity_type:
            sql += " WHERE entity_type = %s"
            params = (entity_type,)
        with self.pool.connection() as conn:
            rows = conn.execute(sql + " ORDER BY entity_type, entity_id", params).fetchall()
        return [{"entity_id": r["entity_id"], "entity_type": r["entity_type"], "display_name": self.label(r),
                 "status": r["status"], "tenant_id": r["tenant_id"]} for r in rows]

    def erase_member(self, member_id: str, requested_by: str, reason: str, request_id: str) -> str:
        """Crypto-erasure: delete the wrapped key and alias rows, clear the encrypted name. Ledger rows stay."""
        with self.pool.connection() as conn, conn.transaction():
            exists = conn.execute("SELECT 1 FROM entities WHERE entity_id = %s AND entity_type = 'member'",
                                  (member_id,)).fetchone()
            if exists is None:
                outcome = "refused"
            else:
                conn.execute("DELETE FROM member_keys WHERE member_id = %s", (member_id,))
                conn.execute("DELETE FROM entity_aliases WHERE entity_id = %s", (member_id,))
                conn.execute("UPDATE entities SET display_name_enc = NULL, status = 'erased' WHERE entity_id = %s",
                             (member_id,))
                outcome = "erased"
            conn.execute("INSERT INTO erasure_requests (request_id, member_id, requested_by, reason, outcome) "
                         "VALUES (%s,%s,%s,%s,%s)", (request_id, member_id, requested_by, reason, outcome))
        return outcome

    def erasure_log(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT * FROM erasure_requests ORDER BY requested_at DESC LIMIT %s",
                                (limit,)).fetchall()
        for r in rows:
            r["requested_at"] = r["requested_at"].isoformat()
        return rows

    # ----- documents and retrieval -----
    def upsert_document(self, doc: dict[str, Any], chunks: list[dict[str, Any]]) -> None:
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                """INSERT INTO documents (doc_id, title, version, effective_from, effective_to, access_scope, sha256)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (doc_id) DO UPDATE SET title = EXCLUDED.title, version = EXCLUDED.version,
                     effective_from = EXCLUDED.effective_from, effective_to = EXCLUDED.effective_to,
                     access_scope = EXCLUDED.access_scope, sha256 = EXCLUDED.sha256, ingested_at = now()""",
                (doc["doc_id"], doc["title"], doc["version"], doc["effective_from"], doc.get("effective_to"),
                 doc["access_scope"], doc["sha256"]),
            )
            conn.execute("DELETE FROM chunks WHERE doc_id = %s", (doc["doc_id"],))
            for c in chunks:
                conn.execute(
                    "INSERT INTO chunks (chunk_id, doc_id, chunk_index, content, embedding, embedding_model) "
                    "VALUES (%s,%s,%s,%s,%s::vector,%s)",
                    (c["chunk_id"], doc["doc_id"], c["chunk_index"], c["content"], _vector(c["embedding"]),
                     c["embedding_model"]),
                )

    def documents(self) -> list[dict[str, Any]]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT d.doc_id, d.title, d.version, d.effective_from, d.effective_to, d.access_scope,
                          d.sha256, count(c.chunk_id) AS chunks
                   FROM documents d LEFT JOIN chunks c ON c.doc_id = d.doc_id
                   GROUP BY d.doc_id ORDER BY d.doc_id""").fetchall()
        return [{"doc_id": r["doc_id"], "title": r["title"], "version": r["version"],
                 "effective_from": r["effective_from"].isoformat(),
                 "effective_to": r["effective_to"].isoformat() if r["effective_to"] else None,
                 "access_scope": r["access_scope"], "sha256": r["sha256"], "chunks": r["chunks"]} for r in rows]

    def search_chunks(self, embedding: list[float], scopes: list[str], valid_at: date, k: int) -> list[dict[str, Any]]:
        """Nearest chunks among documents effective at valid_at and readable by the caller's scopes."""
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT c.chunk_id, c.doc_id, c.content, d.title, d.version, d.access_scope,
                          1 - (c.embedding <=> %s::vector) AS score
                   FROM chunks c JOIN documents d ON d.doc_id = c.doc_id
                   WHERE d.access_scope = ANY(%s) AND d.effective_from <= %s
                     AND (d.effective_to IS NULL OR %s < d.effective_to)
                   ORDER BY c.embedding <=> %s::vector LIMIT %s""",
                (_vector(embedding), scopes, valid_at, valid_at, _vector(embedding), k),
            ).fetchall()
        return [{"chunk_id": r["chunk_id"], "doc_id": r["doc_id"], "content": r["content"], "title": r["title"],
                 "version": r["version"], "access_scope": r["access_scope"], "score": float(r["score"])} for r in rows]

    # ----- audit -----
    def record_audit(self, *, request_id: str, service: str, principal_id: str | None, action: str,
                     decision: str, verdict: str | None = None, member_id: str | None = None,
                     valid_at: date | None = None, known_as_of: datetime | None = None,
                     question_sha256: str | None = None, detail: dict | None = None) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                """INSERT INTO audit_events (request_id, service, principal_id, action, decision, verdict, member_id,
                   valid_at, known_as_of, question_sha256, detail) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (request_id, service, principal_id, action, decision, verdict, member_id, valid_at, known_as_of,
                 question_sha256, Jsonb(detail or {})),
            )

    def audit_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT * FROM audit_events ORDER BY event_id DESC LIMIT %s", (limit,)).fetchall()
        for r in rows:
            r["event_time"] = r["event_time"].isoformat()
            r["valid_at"] = r["valid_at"].isoformat() if r["valid_at"] else None
            r["known_as_of"] = r["known_as_of"].isoformat() if r["known_as_of"] else None
        return rows

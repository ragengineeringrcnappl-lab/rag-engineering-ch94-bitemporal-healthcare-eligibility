"""Document ingestion pipeline: fixture file -> chunks (LangChain splitter) -> embeddings -> pgvector."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.ingestion.chunking import chunk_text


def load_documents(fixtures_dir: str) -> list[dict]:
    raw = json.loads((Path(fixtures_dir) / "benefit_documents.json").read_text(encoding="utf-8"))
    return raw["documents"]


def ingest_documents(fixtures_dir: str, embedder, repo) -> dict:
    stats = {"documents": 0, "chunks": 0}
    for doc in load_documents(fixtures_dir):
        digest = hashlib.sha256(doc["text"].encode("utf-8")).hexdigest()
        pieces = chunk_text(doc["text"])
        vectors = embedder.embed_documents(pieces)
        chunks = [
            {"chunk_id": f"{doc['doc_id']}#{i}", "chunk_index": i, "content": piece,
             "embedding": vector, "embedding_model": getattr(embedder, "model_id", type(embedder).__name__)}
            for i, (piece, vector) in enumerate(zip(pieces, vectors))
        ]
        repo.upsert_document(
            {"doc_id": doc["doc_id"], "title": doc["title"], "version": doc["version"],
             "effective_from": doc["effective_from"], "effective_to": doc.get("effective_to"),
             "access_scope": doc["access_scope"], "sha256": digest},
            chunks,
        )
        stats["documents"] += 1
        stats["chunks"] += len(chunks)
    return stats

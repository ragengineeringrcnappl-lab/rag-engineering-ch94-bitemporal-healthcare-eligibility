"""Agent 11: ingestion. Loads benefit and network documents, chunks them, embeds them and upserts them.

Re-running ingestion is idempotent: a document is replaced when its content hash changes.
"""

from __future__ import annotations

import asyncio

from app.ingestion.pipeline import ingest_documents


async def run(state: dict, deps) -> dict:
    return await asyncio.to_thread(ingest_documents, deps.settings.fixtures_dir, deps.embedder, deps.repo)

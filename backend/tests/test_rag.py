import asyncio
from pathlib import Path

import pytest
from pymongo.errors import OperationFailure

from app.db import Db
from app.rag.ingest import ensure_vector_index, ingest
from app.rag.retrieval import INDEX_NAME, retrieve
from tests.fakes import FakeEmbeddings

DOCS = {
    "refunds.md": "# Refunds\n\nA full refund is given on cancellation. Refund within 14 days.",
    "baggage.md": "# Baggage\n\nOne baggage item up to 23 kg. Extra baggage costs more.",
    "documents.md": "# Documents\n\nBring a valid passport. A passport is required.",
}


# Ingests fake-embedded docs and retrieves the closest chunk through Atlas $vectorSearch.
async def test_ingest_and_retrieve(db: Db, tmp_path: Path):
    for name, text in DOCS.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    emb = FakeEmbeddings()
    dims = await ingest(db, emb, tmp_path)
    try:
        await ensure_vector_index(db, dims)
    except OperationFailure as exc:
        pytest.skip(f"Atlas Search not available on this MongoDB: {exc}")
    for _ in range(60):  # the index builds asynchronously
        cursor = await db.knowledge_chunks.list_search_indexes(INDEX_NAME)
        if [ix async for ix in cursor if ix.get("queryable")]:
            break
        await asyncio.sleep(1)
    else:
        pytest.skip("vector index did not become queryable in time")
    hits = await retrieve(db, emb, "How do I get a refund?", k=1)
    assert [h["source"] for h in hits] == ["refunds.md"]
    hits = await retrieve(db, emb, "need a passport", k=1)
    assert hits[0]["source"] == "documents.md" and "score" in hits[0]
    assert await ingest(db, emb, tmp_path) == dims
    assert await db.knowledge_chunks.count_documents({}) == 3

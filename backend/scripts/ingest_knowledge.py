"""Ingests knowledge/*.md into MongoDB and ensures the Atlas vector index.

Run from backend/:  uv run python -m scripts.ingest_knowledge
"""

import asyncio

from app.config import get_settings
from app.db import create_client
from app.rag.embeddings import get_embeddings
from app.rag.ingest import ensure_vector_index, ingest


# Runs ingestion, then creates the vector search index if it does not exist yet.
async def main() -> None:
    client = create_client()
    db = client[get_settings().mongodb_db]
    try:
        dims = await ingest(db, get_embeddings())
        created = await ensure_vector_index(db, dims)
        count = await db.knowledge_chunks.count_documents({})
        print(f"Ingested {count} chunks ({dims} dims); vector index created: {created}")
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())

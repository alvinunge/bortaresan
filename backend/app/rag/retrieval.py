from typing import Any

from langchain_core.embeddings import Embeddings

from app.db import Db

INDEX_NAME = "knowledge_vector_index"
EMBEDDING_PATH = "embedding"


# Returns the top-k knowledge chunks (text + source name) closest to the query via $vectorSearch.
async def retrieve(db: Db, embeddings: Embeddings, query: str, k: int = 4) -> list[dict[str, Any]]:
    vector = await embeddings.aembed_query(query)
    pipeline: list[dict[str, Any]] = [
        {
            "$vectorSearch": {
                "index": INDEX_NAME,
                "path": EMBEDDING_PATH,
                "queryVector": vector,
                "numCandidates": max(50, k * 10),
                "limit": k,
            }
        },
        {"$project": {"_id": 0, "text": 1, "source": 1, "score": {"$meta": "vectorSearchScore"}}},
    ]
    cursor = await db.knowledge_chunks.aggregate(pipeline)
    return await cursor.to_list()

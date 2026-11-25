import uuid
from pathlib import Path

from langchain_core.embeddings import Embeddings
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter
from pymongo import ReplaceOne
from pymongo.operations import SearchIndexModel

from app.db import Db
from app.rag.retrieval import EMBEDDING_PATH, INDEX_NAME

KNOWLEDGE_DIR = Path(__file__).resolve().parents[3] / "knowledge"
HEADERS = [("#", "h1"), ("##", "h2"), ("###", "h3")]
CHUNK_SIZE = 900
CHUNK_OVERLAP = 120


# Splits one markdown file by heading, then into size-limited overlapping chunks; each chunk
# is prefixed with its heading path so it makes sense on its own.
def chunk_markdown(text: str) -> list[str]:
    sections = MarkdownHeaderTextSplitter(HEADERS, strip_headers=True).split_text(text)
    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    chunks: list[str] = []
    for part in splitter.split_documents(sections):
        title = " > ".join(part.metadata[h] for _, h in HEADERS if h in part.metadata)
        chunks.append(f"{title}\n\n{part.page_content}" if title else part.page_content)
    return chunks


# Reads every markdown file in the directory as (source, chunk index, chunk text) tuples.
def _load_chunks(directory: Path) -> list[tuple[str, int, str]]:
    return [
        (path.name, i, chunk)
        for path in sorted(directory.glob("*.md"))
        for i, chunk in enumerate(chunk_markdown(path.read_text(encoding="utf-8")))
    ]


# Chunks and embeds every markdown file, upserts by (source, chunk) and deletes stale chunks
# (removed files or shrunk documents). Re-running is idempotent. Returns the embedding size.
async def ingest(db: Db, embeddings: Embeddings, directory: Path = KNOWLEDGE_DIR) -> int:
    items = _load_chunks(directory)
    if not items:
        raise RuntimeError(f"No markdown found in {directory}")
    vectors = await embeddings.aembed_documents([text for _, _, text in items])
    run_id = uuid.uuid4().hex
    await db.knowledge_chunks.bulk_write(
        [
            ReplaceOne(
                {"source": source, "chunk": i},
                {"source": source, "chunk": i, "text": text, EMBEDDING_PATH: vec, "run": run_id},
                upsert=True,
            )
            for (source, i, text), vec in zip(items, vectors, strict=True)
        ]
    )
    await db.knowledge_chunks.delete_many({"run": {"$ne": run_id}})
    await db.knowledge_chunks.create_index([("source", 1), ("chunk", 1)], unique=True)
    return len(vectors[0])


# Creates the Atlas vector search index if missing, sized to the model's real output dimensions.
async def ensure_vector_index(db: Db, dims: int) -> bool:
    existing = {ix["name"] async for ix in await db.knowledge_chunks.list_search_indexes()}
    if INDEX_NAME in existing:
        return False
    definition = {
        "fields": [
            {
                "type": "vector",
                "path": EMBEDDING_PATH,
                "numDimensions": dims,
                "similarity": "cosine",
            }
        ]
    }
    model = SearchIndexModel(definition=definition, name=INDEX_NAME, type="vectorSearch")
    await db.knowledge_chunks.create_search_index(model)
    return True

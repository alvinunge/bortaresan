import asyncio
import logging

from fastapi import FastAPI
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.mongodb import MongoDBSaver
from langgraph.store.mongodb import MongoDBStore
from pymongo import MongoClient

from app.agent.graph import build_graph
from app.agent.resilience import AGENT_RETRY
from app.agent.tools import build_tools
from app.config import get_settings
from app.db import Db
from app.rag.embeddings import get_embeddings

log = logging.getLogger(__name__)


# Builds the checkpointer, long-term store and compiled graph once and puts them on app.state.
# The LangGraph Mongo packages use a sync client (their async methods run in a thread pool).
# Returns that client so the lifespan can close it.
async def init_agent(app: FastAPI, db: Db) -> MongoClient:  # type: ignore[type-arg]
    s = get_settings()
    sync_client: MongoClient = MongoClient(s.mongodb_uri, tz_aware=True)  # type: ignore[type-arg]

    def build() -> None:
        saver = MongoDBSaver(sync_client, db_name=s.mongodb_db)
        store = MongoDBStore(sync_client[s.mongodb_db]["memories"])

        # Placeholder key keeps startup working without a key; Gemini calls then fail per request.
        def llm(name: str) -> ChatGoogleGenerativeAI:
            # max_retries=0: the fallback chain and the node retry policy do the retrying.
            return ChatGoogleGenerativeAI(
                model=name, google_api_key=s.google_api_key or "unset", max_retries=0
            )

        fallbacks = [llm(m) for m in dict.fromkeys(s.gemini_fallback_models) if m != s.gemini_model]
        tools = build_tools(db, get_embeddings(), store)
        app.state.graph = build_graph(
            llm(s.gemini_model),
            tools,
            saver,
            store,
            fallbacks,
            model_timeout=s.gemini_timeout_seconds,
        )
        worst = (len(fallbacks) + 1) * AGENT_RETRY.max_attempts * s.gemini_timeout_seconds
        if worst > s.chat_turn_timeout_seconds:
            log.warning(
                "worst-case model time %ss exceeds the %ss turn budget; the budget cuts it off",
                worst,
                s.chat_turn_timeout_seconds,
            )
        app.state.store = store

    await asyncio.to_thread(build)
    await db.chat_threads.create_index("thread_id", unique=True)
    await db.chat_threads.create_index([("user_id", 1), ("updated_at", -1)])
    return sync_client

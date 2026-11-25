from collections.abc import AsyncIterator, Iterator
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult


class FakeModel(GenericFakeChatModel):
    """Fake chat model that accepts bind_tools (returns itself)."""

    # Use the non-streaming path so tool calls survive (the fake's streaming drops them).
    _stream = BaseChatModel._stream
    _astream = BaseChatModel._astream

    # Tool binding is irrelevant for scripted replies.
    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeModel":
        return self


class ScriptedModel(BaseChatModel):
    """Chat model driven by a script: each call takes the next item and streams it.

    An item is an Exception (raised before any output) or a list of chunks (strings, or
    content-block lists) where an Exception entry is raised mid-stream.
    """

    script: Iterator[Any]
    model: str = "scripted"

    @property
    def _llm_type(self) -> str:
        return "scripted"

    # Tool binding is irrelevant for scripted replies.
    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        return self

    # Non-streaming path: joins the scripted chunks (raising scripted errors).
    def _generate(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kw: Any
    ) -> ChatResult:
        raise NotImplementedError

    # Streams the next scripted item.
    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: Any = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        item = next(self.script)
        if isinstance(item, Exception):
            raise item
        for part in item:
            if isinstance(part, Exception):
                raise part
            yield ChatGenerationChunk(message=AIMessageChunk(content=part))

    # Async generate used when no streaming handler is attached: collect the stream.
    async def _agenerate(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kw: Any
    ) -> ChatResult:
        parts = [c.message.content async for c in self._astream(messages)]
        text = "".join(p if isinstance(p, str) else p[0]["text"] for p in parts)  # type: ignore[index]
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])


class FakeEmbeddings(Embeddings):
    """Deterministic keyword-count embeddings: one dimension per keyword, no network."""

    KEYWORDS = ("refund", "baggage", "passport", "wheelchair", "group", "kickoff")

    # Counts keyword occurrences (case-insensitive); never an all-zero vector (cosine needs one).
    def _vec(self, text: str) -> list[float]:
        low = text.lower()
        return [float(low.count(k)) for k in self.KEYWORDS] + [0.01]

    # Embeds documents.
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    # Embeds one query.
    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

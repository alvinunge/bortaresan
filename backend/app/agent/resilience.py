import asyncio
import logging
from collections.abc import Sequence
from typing import Any

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from langgraph.types import RetryPolicy

log = logging.getLogger(__name__)

TRANSIENT_CODES = {429, 500, 502, 503, 504}
TRANSIENT_STATUSES = {"UNAVAILABLE", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED"}
OVERLOAD_MESSAGE = "Assistenten är överbelastad just nu. Försök igen om en liten stund."


class TransientModelError(Exception):
    """A model call failed with a retryable error; the original is chained as the cause."""


# Walks the exception and its causes, returning the first HTTP-like status code found.
def status_code(exc: BaseException | None) -> int | None:
    while exc is not None:
        code = getattr(exc, "code", None)
        if isinstance(code, int):
            return code
        exc = exc.__cause__
    return None


# True for overload, rate-limit and timeout errors that are worth retrying or falling back on.
def is_transient(exc: BaseException) -> bool:
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, TransientModelError | TimeoutError | httpx.TimeoutException):
            return True
        if getattr(seen, "code", None) in TRANSIENT_CODES:
            return True
        if getattr(seen, "status", None) in TRANSIENT_STATUSES:
            return True
        seen = seen.__cause__
    return False


# Retry predicate for the agent node: logs the failure (no prompt or user data) and decides.
def retry_on(exc: Exception) -> bool:
    transient = is_transient(exc)
    if transient:
        log.warning("agent step failed (status=%s), retrying if attempts remain", status_code(exc))
    return transient


# Retries the agent node with exponential backoff and jitter (1 s, 2 s, ...).
AGENT_RETRY = RetryPolicy(
    initial_interval=1.0, backoff_factor=2.0, max_attempts=3, retry_on=retry_on
)


# Wraps a model so transient failures and calls slower than `timeout` seconds become
# TransientModelError (the only error fallbacks catch).
def _guard(model: BaseChatModel, tools: Sequence[Any], timeout: float) -> Runnable[Any, Any]:
    bound = model.bind_tools(tools)
    name = getattr(model, "model", type(model).__name__)

    # Calls the model, logging and converting transient errors.
    async def call(messages: Any, config: RunnableConfig) -> Any:
        try:
            async with asyncio.timeout(timeout):
                return await bound.ainvoke(messages, config)
        except Exception as exc:
            if not is_transient(exc):
                raise
            if isinstance(exc, TimeoutError):
                log.warning("model %s timed out after %ss, trying next", name, timeout)
            else:
                log.warning("model %s failed (status=%s), trying next", name, status_code(exc))
            raise TransientModelError(f"{name} unavailable") from exc

    return RunnableLambda(call)


# Primary model with tools bound, then each fallback model; only transient errors move on.
def build_chat_model(
    primary: BaseChatModel,
    fallbacks: Sequence[BaseChatModel],
    tools: Sequence[Any],
    timeout: float,
) -> Runnable[Any, Any]:
    chain = _guard(primary, tools, timeout)
    if not fallbacks:
        return chain
    return chain.with_fallbacks(
        [_guard(m, tools, timeout) for m in fallbacks], exceptions_to_handle=(TransientModelError,)
    )

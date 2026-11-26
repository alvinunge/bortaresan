import asyncio
from collections.abc import Awaitable, Callable

from app.agent.resilience import is_transient


# Awaits fn(), retrying transient errors (overload, rate limit, timeout) with exponential backoff.
async def retry_transient[T](
    fn: Callable[[], Awaitable[T]], attempts: int = 3, base_delay: float = 2.0
) -> T:
    attempt = 0
    while True:
        try:
            return await fn()
        except Exception as exc:
            attempt += 1
            if attempt >= attempts or not is_transient(exc):
                raise
            await asyncio.sleep(base_delay * 2 ** (attempt - 1))

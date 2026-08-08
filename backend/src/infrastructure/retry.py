from collections.abc import Callable
from typing import Any


async def with_retries(fn: Callable, *args: Any, session: Any = None, retries: int = 2, **kwargs: Any) -> Any:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return await fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - any failure must degrade to {"error": ...}, not crash the tool
            last_error = exc
            if session is not None:
                await session.rollback()
    return {"error": str(last_error)}

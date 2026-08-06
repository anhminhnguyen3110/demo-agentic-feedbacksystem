from typing import Any, Callable


async def with_retries(fn: Callable, *args: Any, retries: int = 2, **kwargs: Any) -> Any:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return await fn(*args, **kwargs)
        except Exception as exc:
            last_error = exc
    return {"error": str(last_error)}

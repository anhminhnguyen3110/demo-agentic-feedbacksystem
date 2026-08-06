import pytest

from src.infrastructure.retry import with_retries


@pytest.mark.asyncio
async def test_with_retries_returns_result_on_success():
    async def ok(x):
        return x * 2

    result = await with_retries(ok, 3)
    assert result == 6


@pytest.mark.asyncio
async def test_with_retries_returns_error_dict_after_exhausting_attempts():
    calls = {"count": 0}

    async def always_fails():
        calls["count"] += 1
        raise RuntimeError("boom")

    result = await with_retries(always_fails, retries=2)

    assert calls["count"] == 3
    assert "error" in result
    assert "boom" in result["error"]

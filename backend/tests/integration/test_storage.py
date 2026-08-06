import pytest

from src.infrastructure import storage


@pytest.mark.asyncio
async def test_put_and_get_object_roundtrip():
    storage.put_object("test/roundtrip.txt", b"hello world", "text/plain")
    result = storage.get_object("test/roundtrip.txt")
    assert result == b"hello world"

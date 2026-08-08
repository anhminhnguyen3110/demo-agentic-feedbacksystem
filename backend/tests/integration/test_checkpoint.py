import uuid

import pytest

from src.infrastructure.checkpoint import checkpointer_lifespan


@pytest.mark.asyncio
async def test_checkpointer_lifespan_yields_working_saver(postgres_container):
    conn_string = postgres_container.get_connection_url().replace("+asyncpg", "")
    async with checkpointer_lifespan(conn_string) as checkpointer:
        config = {
            "configurable": {
                "thread_id": f"test-thread-{uuid.uuid4()}",
                "checkpoint_ns": "",
            }
        }
        checkpoint = {
            "v": 1,
            "id": str(uuid.uuid4()),
            "ts": "2024-01-01T00:00:00+00:00",
            "channel_values": {},
            "channel_versions": {},
            "versions_seen": {},
        }
        await checkpointer.aput(config, checkpoint, {"source": "input", "step": 1, "writes": {}}, {})
        tuple_ = await checkpointer.aget_tuple(config)
        assert tuple_ is not None
        assert tuple_.checkpoint["id"] == checkpoint["id"]

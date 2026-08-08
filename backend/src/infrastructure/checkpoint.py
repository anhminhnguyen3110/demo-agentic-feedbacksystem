import asyncio
import sys
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore

from src.infrastructure.config.settings import settings

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@asynccontextmanager
async def checkpointer_lifespan(conn_string: str | None = None):
    async with AsyncPostgresSaver.from_conn_string(conn_string or settings.checkpoint_database_url) as checkpointer:
        await checkpointer.setup()
        yield checkpointer


@asynccontextmanager
async def store_lifespan(conn_string: str | None = None):
    """Durable cross-thread store backing the agent's /memories/ namespace, so what it
    learns about a customer survives process restarts and later submissions."""
    async with AsyncPostgresStore.from_conn_string(conn_string or settings.checkpoint_database_url) as store:
        await store.setup()
        yield store

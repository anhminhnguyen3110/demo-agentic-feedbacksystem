import pytest
import pytest_asyncio
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient
from langgraph.store.memory import InMemoryStore
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from testcontainers.community.minio import MinioContainer
from testcontainers.community.postgres import PostgresContainer

from src.infrastructure import storage
from src.infrastructure.checkpoint import checkpointer_lifespan
from src.infrastructure.database.base import Base
from src.infrastructure.database.session import get_session
from src.infrastructure.dependencies import get_checkpointer, get_store
from src.interfaces.main import app


@pytest.fixture(scope="session")
def postgres_container():
    with PostgresContainer("pgvector/pgvector:pg16", driver="asyncpg") as container:
        yield container


@pytest_asyncio.fixture
async def db_session(postgres_container):
    engine = create_async_engine(postgres_container.get_connection_url())
    async with engine.begin() as conn:
        await conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture(scope="session")
def minio_container():
    with MinioContainer() as container:
        yield container


@pytest.fixture(autouse=True)
def _patch_minio_client(minio_container, monkeypatch):
    monkeypatch.setattr(storage, "_client", minio_container.get_client())
    monkeypatch.setattr(storage, "_bucket_ensured", False)


@pytest_asyncio.fixture
async def tmp_checkpointer(postgres_container):
    conn_string = postgres_container.get_connection_url().replace("+asyncpg", "")
    async with checkpointer_lifespan(conn_string) as checkpointer:
        yield checkpointer


@pytest_asyncio.fixture
async def client(db_session):
    async def override_get_session():
        yield db_session

    async def override_get_checkpointer():
        return None

    test_store = InMemoryStore()

    async def override_get_store():
        return test_store

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_checkpointer] = override_get_checkpointer
    app.dependency_overrides[get_store] = override_get_store
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()

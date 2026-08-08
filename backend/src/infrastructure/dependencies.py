from typing import Annotated

from fastapi import Depends, Request
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.base import BaseStore
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.infrastructure.database.session import async_session_factory, get_session

AsyncSessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """A session factory, not a request-scoped session: for work that must outlive the
    request that started it (the background agent run), so it can't depend on `get_session`,
    whose session closes when the request ends."""
    return async_session_factory


SessionFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]


def get_checkpointer(request: Request) -> AsyncPostgresSaver:
    return request.app.state.checkpointer


CheckpointerDep = Annotated[AsyncPostgresSaver, Depends(get_checkpointer)]


def get_store(request: Request) -> BaseStore:
    return request.app.state.store


StoreDep = Annotated[BaseStore, Depends(get_store)]

from typing import Annotated

from fastapi import Depends, Request
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.base import BaseStore
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.database.session import get_session

AsyncSessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_checkpointer(request: Request) -> AsyncPostgresSaver:
    return request.app.state.checkpointer


CheckpointerDep = Annotated[AsyncPostgresSaver, Depends(get_checkpointer)]


def get_store(request: Request) -> BaseStore:
    return request.app.state.store


StoreDep = Annotated[BaseStore, Depends(get_store)]

from typing import Annotated

from fastapi import Depends, Request
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.database.session import get_session

AsyncSessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_checkpointer(request: Request) -> AsyncPostgresSaver:
    return request.app.state.checkpointer


CheckpointerDep = Annotated[AsyncPostgresSaver, Depends(get_checkpointer)]

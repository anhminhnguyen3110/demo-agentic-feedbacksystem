import sqlalchemy as sa
import pytest


@pytest.mark.asyncio
async def test_session_executes_select_one(db_session):
    result = await db_session.execute(sa.text("SELECT 1"))
    assert result.scalar_one() == 1

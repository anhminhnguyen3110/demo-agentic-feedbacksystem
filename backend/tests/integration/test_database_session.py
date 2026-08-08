import pytest
import sqlalchemy as sa

from src.infrastructure.database.base import Base

# Ad-hoc table registered on Base.metadata so the db_session fixture's
# drop_all/create_all actually manages it, proving per-test isolation.
_isolation_probe = sa.Table(
    "isolation_probe",
    Base.metadata,
    sa.Column("id", sa.Integer, primary_key=True),
)


@pytest.mark.asyncio
async def test_session_executes_select_one(db_session):
    result = await db_session.execute(sa.text("SELECT 1"))
    assert result.scalar_one() == 1


@pytest.mark.asyncio
async def test_db_session_isolation_first(db_session):
    await db_session.execute(_isolation_probe.insert().values(id=1))
    await db_session.commit()
    result = await db_session.execute(sa.select(_isolation_probe.c.id))
    assert result.scalars().all() == [1]


@pytest.mark.asyncio
async def test_db_session_isolation_second(db_session):
    # If db_session didn't reset the schema between tests, this insert
    # would violate the primary key left over from the previous test.
    await db_session.execute(_isolation_probe.insert().values(id=1))
    await db_session.commit()
    result = await db_session.execute(sa.select(_isolation_probe.c.id))
    assert result.scalars().all() == [1]

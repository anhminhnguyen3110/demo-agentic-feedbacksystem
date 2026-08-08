import pytest
import sqlalchemy as sa

from src.modules.feedback.models import CsGuideline, Customer, Policy
from src.modules.feedback.seed_data import seed


@pytest.mark.asyncio
async def test_seed_populates_customers_policies_guidelines(db_session):
    await seed(db_session)

    customer_count = await db_session.scalar(sa.select(sa.func.count()).select_from(Customer))
    policy_count = await db_session.scalar(sa.select(sa.func.count()).select_from(Policy))
    guideline_count = await db_session.scalar(sa.select(sa.func.count()).select_from(CsGuideline))

    assert customer_count == 5
    assert policy_count == 5
    assert guideline_count == 5


@pytest.mark.asyncio
async def test_seed_is_idempotent(db_session):
    await seed(db_session)
    await seed(db_session)

    customer_count = await db_session.scalar(sa.select(sa.func.count()).select_from(Customer))
    assert customer_count == 5

import pytest
import sqlalchemy as sa

from src.modules.feedback.models import CsGuideline, Customer, Policy
from src.modules.feedback.seed_data import CS_GUIDELINES, CUSTOMERS, POLICIES, seed


@pytest.mark.asyncio
async def test_seed_populates_customers_policies_guidelines(db_session):
    await seed(db_session)

    customer_count = await db_session.scalar(sa.select(sa.func.count()).select_from(Customer))
    policy_count = await db_session.scalar(sa.select(sa.func.count()).select_from(Policy))
    guideline_count = await db_session.scalar(sa.select(sa.func.count()).select_from(CsGuideline))

    # Asserted against the source lists, not a hardcoded number, so adding a
    # seed entry never leaves this test silently stale.
    assert customer_count == len(CUSTOMERS)
    assert policy_count == len(POLICIES)
    assert guideline_count == len(CS_GUIDELINES)


@pytest.mark.asyncio
async def test_seed_is_idempotent(db_session):
    await seed(db_session)
    await seed(db_session)

    customer_count = await db_session.scalar(sa.select(sa.func.count()).select_from(Customer))
    assert customer_count == 5

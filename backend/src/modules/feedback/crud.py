from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.modules.feedback.models import Customer, CsGuideline, FeedbackSubmission, Policy


async def get_customer_profile(session: AsyncSession, customer_id: int) -> Customer | None:
    result = await session.execute(
        select(Customer)
        .where(Customer.id == customer_id)
        .options(selectinload(Customer.tickets), selectinload(Customer.orders))
    )
    return result.scalar_one_or_none()


async def search_policies(session: AsyncSession, query_embedding: list[float], top_k: int = 3) -> list[Policy]:
    result = await session.scalars(
        select(Policy).order_by(Policy.embedding.cosine_distance(query_embedding)).limit(top_k)
    )
    return list(result.all())


async def search_cs_guidelines(
    session: AsyncSession, query_embedding: list[float], top_k: int = 3
) -> list[CsGuideline]:
    result = await session.scalars(
        select(CsGuideline).order_by(CsGuideline.embedding.cosine_distance(query_embedding)).limit(top_k)
    )
    return list(result.all())


async def create_feedback_submission(
    session: AsyncSession, customer_id: int | None, channel: str, text: str
) -> FeedbackSubmission:
    submission = FeedbackSubmission(customer_id=customer_id, channel=channel, text=text, status="processing")
    session.add(submission)
    await session.commit()
    await session.refresh(submission)
    return submission


async def update_feedback_submission(
    session: AsyncSession,
    submission: FeedbackSubmission,
    classification: dict,
    report: dict,
    status: str,
) -> FeedbackSubmission:
    submission.classification = classification
    submission.report = report
    submission.status = status
    await session.commit()
    await session.refresh(submission)
    return submission


async def get_feedback_submission(session: AsyncSession, submission_id: int) -> FeedbackSubmission | None:
    result = await session.execute(select(FeedbackSubmission).where(FeedbackSubmission.id == submission_id))
    return result.scalar_one_or_none()

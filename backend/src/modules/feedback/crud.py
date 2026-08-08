from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.modules.feedback.models import (
    AgentAction,
    Attachment,
    CsGuideline,
    Customer,
    FeedbackSubmission,
    Policy,
)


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
    session: AsyncSession, customer_id: int | None, channel: str, text: str, auto_mode: bool = False
) -> FeedbackSubmission:
    submission = FeedbackSubmission(
        customer_id=customer_id, channel=channel, text=text, status="queued", auto_mode=auto_mode
    )
    session.add(submission)
    await session.commit()
    await session.refresh(submission)
    return submission


async def list_feedback_submissions(session: AsyncSession, limit: int = 200) -> list[FeedbackSubmission]:
    result = await session.scalars(
        select(FeedbackSubmission)
        .options(selectinload(FeedbackSubmission.customer))
        .order_by(FeedbackSubmission.id.desc())
        .limit(limit)
    )
    return list(result.all())


async def update_feedback_submission(
    session: AsyncSession,
    submission: FeedbackSubmission,
    classification: dict | None,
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
    result = await session.execute(
        select(FeedbackSubmission)
        .options(selectinload(FeedbackSubmission.customer))
        .where(FeedbackSubmission.id == submission_id)
    )
    return result.scalar_one_or_none()


async def create_attachment(
    session: AsyncSession, submission_id: int, filename: str, mime_type: str, object_key: str, extracted_text: str | None
) -> Attachment:
    attachment = Attachment(
        submission_id=submission_id, filename=filename, mime_type=mime_type, object_key=object_key, extracted_text=extracted_text
    )
    session.add(attachment)
    await session.commit()
    await session.refresh(attachment)
    return attachment


async def get_attachments_for_submission(session: AsyncSession, submission_id: int) -> list[Attachment]:
    result = await session.scalars(
        select(Attachment).where(Attachment.submission_id == submission_id).order_by(Attachment.id)
    )
    return list(result.all())


async def create_agent_action(
    session: AsyncSession,
    submission_id: int,
    action_type: str,
    detail: str,
    policy_reference: str | None,
) -> AgentAction:
    action = AgentAction(
        submission_id=submission_id,
        action_type=action_type,
        detail=detail,
        policy_reference=policy_reference,
    )
    session.add(action)
    await session.commit()
    await session.refresh(action)
    return action


async def get_agent_actions(session: AsyncSession, submission_id: int) -> list[AgentAction]:
    result = await session.scalars(
        select(AgentAction).where(AgentAction.submission_id == submission_id).order_by(AgentAction.id)
    )
    return list(result.all())


async def get_attachment(session: AsyncSession, submission_id: int, attachment_id: int) -> Attachment | None:
    result = await session.execute(
        select(Attachment).where(Attachment.id == attachment_id, Attachment.submission_id == submission_id)
    )
    return result.scalar_one_or_none()

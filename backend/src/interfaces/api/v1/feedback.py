from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.infrastructure.dependencies import AsyncSessionDep
from src.modules.feedback.service import FeedbackService

router = APIRouter(prefix="/feedback", tags=["feedback"])


class FeedbackSubmitRequest(BaseModel):
    customer_id: int | None = None
    channel: str
    text: str


class ReviewRequest(BaseModel):
    decision: str


def get_feedback_service(session: AsyncSessionDep) -> FeedbackService:
    return FeedbackService(session)


FeedbackServiceDep = Annotated[FeedbackService, Depends(get_feedback_service)]


@router.post("")
async def submit_feedback(payload: FeedbackSubmitRequest, service: FeedbackServiceDep) -> dict:
    return await service.submit(payload.customer_id, payload.channel, payload.text)


@router.get("/{submission_id}")
async def get_feedback(submission_id: int, service: FeedbackServiceDep) -> dict:
    result = await service.get(submission_id)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result


@router.post("/{submission_id}/review")
async def review_feedback(submission_id: int, payload: ReviewRequest, service: FeedbackServiceDep) -> dict:
    result = await service.review(submission_id, payload.decision)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result

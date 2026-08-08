from typing import Literal

from pydantic import BaseModel


class Classification(BaseModel):
    category: str
    urgency: str
    confidence: float


class FeedbackReport(BaseModel):
    summary: str
    category: str
    urgency: str
    customer_context: str
    policy_references: list[str]
    suggested_actions: list[str]
    confidence: float
    needs_human_review: bool


class ReviewRequest(BaseModel):
    type: Literal["approve", "edit", "reject"]
    edited_action: dict | None = None
    message: str | None = None


class FeedbackSubmitResponse(BaseModel):
    id: int
    status: str


class FeedbackDetailResponse(BaseModel):
    id: int
    status: str
    report: FeedbackReport | None = None


class AttachmentResponse(BaseModel):
    id: int
    filename: str
    mime_type: str
    extracted_text: str | None = None

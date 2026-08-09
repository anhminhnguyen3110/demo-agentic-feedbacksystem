from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Classification(BaseModel):
    category: str
    urgency: str
    confidence: float = Field(ge=0.0, le=1.0)


class FeedbackReport(BaseModel):
    summary: str
    category: str
    urgency: str
    customer_context: str
    policy_references: list[str]
    suggested_actions: list[str]
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human_review: bool


class ReviewRequest(BaseModel):
    type: Literal["approve", "edit", "reject", "respond"]
    edited_action: dict | None = None
    message: str | None = None


class PendingInterrupt(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)


class FeedbackSubmitResponse(BaseModel):
    id: int
    status: str


class FeedbackDetailResponse(BaseModel):
    id: int
    status: str
    report: FeedbackReport | None = None
    created_at: datetime | None = None
    channel: str | None = None
    text: str | None = None
    customer_id: int | None = None
    customer_email: str | None = None
    category: str | None = None
    urgency: str | None = None
    confidence: float | None = None
    auto_mode: bool = False
    pending_interrupt: PendingInterrupt | None = None


class AgentActionResponse(BaseModel):
    id: int
    action_type: str
    detail: str
    policy_reference: str | None = None
    created_at: datetime | None = None


class AttachmentResponse(BaseModel):
    id: int
    filename: str
    mime_type: str
    extracted_text: str | None = None


class BatchRunRequest(BaseModel):
    submission_ids: list[int]


class BatchRunResult(BaseModel):
    id: int
    status: str


class BatchRunResponse(BaseModel):
    results: list[BatchRunResult]
    rollup: dict[str, int]

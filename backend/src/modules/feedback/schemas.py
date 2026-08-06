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

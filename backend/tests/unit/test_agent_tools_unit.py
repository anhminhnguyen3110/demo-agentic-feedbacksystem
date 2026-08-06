import pytest

from src.modules.feedback.schemas import Classification, FeedbackReport
from src.modules.feedback.agent.tools import build_tools


class _FakeStructuredLLM:
    def __init__(self, response: Classification):
        self._response = response

    def with_structured_output(self, schema):
        return self

    async def ainvoke(self, prompt: str) -> Classification:
        return self._response


@pytest.mark.asyncio
async def test_classify_feedback_returns_classification_dict():
    fake_llm = _FakeStructuredLLM(Classification(category="billing_complaint", urgency="medium", confidence=0.9))
    tools, captured_reports, captured_classifications = build_tools(session=None, classifier_llm=fake_llm)
    classify_tool = next(t for t in tools if t.name == "classify_feedback")

    result = await classify_tool.ainvoke({"text": "I was charged twice"})

    assert result["category"] == "billing_complaint"
    assert result["confidence"] == 0.9
    assert captured_reports == []
    assert captured_classifications == [result]


@pytest.mark.asyncio
async def test_generate_report_tool_appends_to_captured_reports():
    fake_llm = _FakeStructuredLLM(Classification(category="billing_complaint", urgency="medium", confidence=0.9))
    tools, captured_reports, _captured_classifications = build_tools(session=None, classifier_llm=fake_llm)
    generate_report_tool = next(t for t in tools if t.name == "generate_report")

    await generate_report_tool.ainvoke(
        {
            "summary": "Customer billed twice",
            "category": "billing_complaint",
            "urgency": "medium",
            "customer_context": "Silver tier",
            "policy_references": ["Billing Dispute Policy"],
            "suggested_actions": ["Refund duplicate charge"],
            "confidence": 0.9,
            "needs_human_review": False,
        }
    )

    assert len(captured_reports) == 1
    assert captured_reports[0]["category"] == "billing_complaint"


def test_generate_report_validates_schema():
    report = FeedbackReport(
        summary="Customer billed twice",
        category="billing_complaint",
        urgency="medium",
        customer_context="Silver tier, 14 months tenure",
        policy_references=["Billing Dispute Policy"],
        suggested_actions=["Refund duplicate charge"],
        confidence=0.9,
        needs_human_review=False,
    )
    assert report.needs_human_review is False

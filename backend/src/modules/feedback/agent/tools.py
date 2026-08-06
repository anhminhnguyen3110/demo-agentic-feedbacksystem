from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.retry import with_retries
from src.modules.feedback import crud
from src.modules.feedback.embeddings import embed_text
from src.modules.feedback.schemas import Classification, FeedbackReport


def build_tools(
    session: AsyncSession, classifier_llm: BaseChatModel
) -> tuple[list, list[dict], list[dict]]:
    captured_reports: list[dict] = []
    captured_classifications: list[dict] = []

    @tool
    async def classify_feedback(text: str) -> dict:
        """Classify customer feedback text into a category and urgency level with a confidence score."""
        structured_classifier = classifier_llm.with_structured_output(Classification)
        result = await structured_classifier.ainvoke(f"Classify this customer feedback.\n\nFeedback: {text}")
        result_dict = result.model_dump()
        captured_classifications.append(result_dict)
        return result_dict

    @tool
    async def get_customer_profile(customer_id: int) -> dict:
        """Look up a customer's tier, tenure, and history by customer id."""
        customer = await with_retries(crud.get_customer_profile, session, customer_id)
        if isinstance(customer, dict) and "error" in customer:
            return customer
        if customer is None:
            return {"found": False}
        return {
            "found": True,
            "email": customer.email,
            "tier": customer.tier,
            "tenure_months": customer.tenure_months,
            "tickets": [t.summary for t in customer.tickets],
            "orders": [{"product_name": o.product_name, "amount_usd": o.amount_usd} for o in customer.orders],
        }

    @tool
    async def get_cs_guidelines(category: str) -> dict:
        """Retrieve the CS workflow guideline text relevant to a feedback category."""
        guidelines = await with_retries(crud.search_cs_guidelines, session, embed_text(category), top_k=2)
        if isinstance(guidelines, dict) and "error" in guidelines:
            return guidelines
        if not guidelines:
            return {"found": False}
        return {"found": True, "guidelines": [g.content for g in guidelines]}

    @tool
    async def get_policy(query: str) -> dict:
        """Retrieve the company policy text relevant to a feedback category or query."""
        policies = await with_retries(crud.search_policies, session, embed_text(query), top_k=2)
        if isinstance(policies, dict) and "error" in policies:
            return policies
        if not policies:
            return {"found": False}
        return {"found": True, "policies": [p.content for p in policies]}

    @tool
    async def generate_report(
        summary: str,
        category: str,
        urgency: str,
        customer_context: str,
        policy_references: list[str],
        suggested_actions: list[str],
        confidence: float,
        needs_human_review: bool,
    ) -> dict:
        """Produce the final structured feedback report for the CS officer."""
        report = FeedbackReport(
            summary=summary,
            category=category,
            urgency=urgency,
            customer_context=customer_context,
            policy_references=policy_references,
            suggested_actions=suggested_actions,
            confidence=confidence,
            needs_human_review=needs_human_review,
        )
        report_dict = report.model_dump()
        captured_reports.append(report_dict)
        return report_dict

    tools = [classify_feedback, get_customer_profile, get_cs_guidelines, get_policy, generate_report]
    return tools, captured_reports, captured_classifications

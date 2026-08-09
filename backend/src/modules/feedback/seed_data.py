import asyncio
from typing import TypedDict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.feedback.embeddings import embed_text
from src.modules.feedback.models import (
    CsGuideline,
    Customer,
    CustomerOrder,
    CustomerTicket,
    Policy,
)


class OrderData(TypedDict):
    product_name: str
    amount_usd: float


class CustomerData(TypedDict):
    id: int
    email: str
    tier: str
    tenure_months: int
    tickets: list[str]
    orders: list[OrderData]


class PolicyData(TypedDict):
    id: int
    title: str
    content: str


class GuidelineData(TypedDict):
    id: int
    category: str
    content: str


CUSTOMERS: list[CustomerData] = [
    {
        "id": 1, "email": "amy.chen@example.com", "tier": "gold", "tenure_months": 36,
        "tickets": ["Late delivery on order #4821, resolved with partial refund"],
        "orders": [{"product_name": "Pro Plan Annual", "amount_usd": 499.00}],
    },
    {
        "id": 2, "email": "bilal.khan@example.com", "tier": "free", "tenure_months": 2,
        "tickets": [],
        "orders": [{"product_name": "Starter Plan Monthly", "amount_usd": 9.00}],
    },
    {
        "id": 3, "email": "carla.reyes@example.com", "tier": "silver", "tenure_months": 14,
        "tickets": ["Billed twice in March, refunded duplicate charge"],
        "orders": [{"product_name": "Plus Plan Monthly", "amount_usd": 29.00}],
    },
    {
        "id": 4, "email": "dev.patel@example.com", "tier": "gold", "tenure_months": 60,
        "tickets": ["Requested data export, completed"],
        "orders": [{"product_name": "Pro Plan Annual", "amount_usd": 499.00}],
    },
    {
        "id": 5, "email": "elin.svensson@example.com", "tier": "free", "tenure_months": 1,
        "tickets": [],
        "orders": [],
    },
]

POLICIES: list[PolicyData] = [
    {"id": 1, "title": "Refund Policy", "content": "Customers on paid plans may request a full refund within 14 days of purchase. Refunds after 14 days are issued at 50% for billing errors only."},
    {"id": 2, "title": "SLA Policy", "content": "Gold tier customers receive a first response within 4 business hours. Silver tier within 12 hours. Free tier within 48 hours."},
    {"id": 3, "title": "Escalation Policy", "content": "Any report of data loss, security concern, or abusive language must be escalated to the engineering or trust-and-safety team immediately, regardless of customer tier."},
    {"id": 4, "title": "Billing Dispute Policy", "content": "Duplicate or erroneous charges are refunded in full once confirmed against the payment processor's transaction log, no tier restriction."},
    {"id": 5, "title": "Churn Retention Policy", "content": "Customers indicating intent to cancel due to price should be offered the next tier down or a 20% loyalty discount for 3 months before cancellation is processed."},
    {"id": 6, "title": "Checkout Outage Policy", "content": "If a checkout or order submission fails and the customer provides screenshot or reproduction evidence, escalate to engineering within 1 business hour regardless of tier. Do not advise the customer to keep retrying payment until the outage is confirmed resolved, to avoid duplicate charges."},
]

CS_GUIDELINES: list[GuidelineData] = [
    {"id": 1, "category": "billing_complaint", "content": "For billing complaints: verify the charge against the payment processor log, check the Refund Policy and Billing Dispute Policy, then issue a refund or explain the charge."},
    {"id": 2, "category": "bug_report", "content": "For bug reports: capture reproduction steps, check for existing known issues, and route to engineering if reproducible; log-only if a duplicate of a known issue."},
    {"id": 3, "category": "feature_request", "content": "For feature requests: log the request with customer tier and tenure for prioritization signal; no direct action required unless it blocks a paying customer's workflow."},
    {"id": 4, "category": "churn_risk", "content": "For churn risk: apply the Churn Retention Policy, offer a retention incentive, and flag the account for a follow-up call if tier is gold or silver."},
    {"id": 5, "category": "abuse_policy_violation", "content": "For abusive or policy-violating feedback: do not engage further, escalate per the Escalation Policy, and flag the account for trust-and-safety review."},
    {"id": 6, "category": "checkout_failure", "content": "For checkout or order-page failures: use any attached screenshot as reproduction evidence, note the exact error code and how many times the customer retried, check the Checkout Outage Policy, and escalate to engineering immediately rather than asking the customer to retry payment again."},
]


async def seed(session: AsyncSession) -> None:
    existing_count = await session.scalar(select(func.count()).select_from(Customer))
    if existing_count:
        return

    for customer_data in CUSTOMERS:
        customer = Customer(
            id=customer_data["id"],
            email=customer_data["email"],
            tier=customer_data["tier"],
            tenure_months=customer_data["tenure_months"],
        )
        session.add(customer)
        for ticket_summary in customer_data["tickets"]:
            session.add(CustomerTicket(customer_id=customer_data["id"], summary=ticket_summary))
        for order in customer_data["orders"]:
            session.add(
                CustomerOrder(
                    customer_id=customer_data["id"],
                    product_name=order["product_name"],
                    amount_usd=order["amount_usd"],
                )
            )

    for policy in POLICIES:
        session.add(
            Policy(
                id=policy["id"],
                title=policy["title"],
                content=policy["content"],
                embedding=await asyncio.to_thread(embed_text, policy["content"]),
            )
        )

    for guideline in CS_GUIDELINES:
        session.add(
            CsGuideline(
                id=guideline["id"],
                category=guideline["category"],
                content=guideline["content"],
                embedding=await asyncio.to_thread(embed_text, guideline["content"]),
            )
        )

    await session.commit()

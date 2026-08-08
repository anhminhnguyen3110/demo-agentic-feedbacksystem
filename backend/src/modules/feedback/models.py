from datetime import datetime

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import JSON, BigInteger, Boolean, ForeignKey, String, Text
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infrastructure.database.base import Base

EMBEDDING_DIM = 384


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(server_default=sql_text("now()"))


class Customer(Base, TimestampMixin):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    tier: Mapped[str] = mapped_column(String(50))
    tenure_months: Mapped[int]

    tickets: Mapped[list["CustomerTicket"]] = relationship(back_populates="customer")
    orders: Mapped[list["CustomerOrder"]] = relationship(back_populates="customer")


class CustomerTicket(Base, TimestampMixin):
    __tablename__ = "customer_tickets"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    summary: Mapped[str] = mapped_column(Text)

    customer: Mapped["Customer"] = relationship(back_populates="tickets")


class CustomerOrder(Base, TimestampMixin):
    __tablename__ = "customer_orders"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    product_name: Mapped[str] = mapped_column(String(255))
    amount_usd: Mapped[float]

    customer: Mapped["Customer"] = relationship(back_populates="orders")


class Policy(Base, TimestampMixin):
    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIM))


class CsGuideline(Base, TimestampMixin):
    __tablename__ = "cs_guidelines"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    category: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIM))


class FeedbackSubmission(Base, TimestampMixin):
    __tablename__ = "feedback_submissions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # No FK: this is the customer id the SUBMITTER claims, not a verified reference -
    # the assessment explicitly requires handling the case where it doesn't match any
    # real customer (get_customer_profile returns found=false). A real FK constraint
    # here would 500 on exactly that case instead of letting the agent handle it -
    # confirmed live: submitting the UI's own "missing customer record" sample crashed
    # with IntegrityError before the agent ever ran.
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    channel: Mapped[str] = mapped_column(String(50))
    text: Mapped[str] = mapped_column(Text)
    classification: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="queued")
    auto_mode: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sql_text("false"))

    customer: Mapped["Customer | None"] = relationship(
        primaryjoin="foreign(FeedbackSubmission.customer_id) == Customer.id", viewonly=True
    )


class Attachment(Base, TimestampMixin):
    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("feedback_submissions.id"))
    filename: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(100))
    object_key: Mapped[str] = mapped_column(String(255))
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)


class AgentAction(Base, TimestampMixin):
    """A side-effecting action the agent took on a submission (escalation, refund,
    log-only). Written by the `record_action` tool, which is HITL-gated."""

    __tablename__ = "agent_actions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("feedback_submissions.id"))
    action_type: Mapped[str] = mapped_column(String(50))
    detail: Mapped[str] = mapped_column(Text)
    policy_reference: Mapped[str | None] = mapped_column(Text, nullable=True)

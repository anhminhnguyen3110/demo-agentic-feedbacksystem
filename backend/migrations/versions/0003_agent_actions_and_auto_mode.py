"""add agent_actions table and auto_mode flag"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "feedback_submissions",
        sa.Column("auto_mode", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_table(
        "agent_actions",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("submission_id", sa.BigInteger, sa.ForeignKey("feedback_submissions.id"), nullable=False),
        sa.Column("action_type", sa.String(50), nullable=False),
        sa.Column("detail", sa.Text, nullable=False),
        sa.Column("policy_reference", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_agent_actions_submission_id", "agent_actions", ["submission_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_actions_submission_id", table_name="agent_actions")
    op.drop_table("agent_actions")
    op.drop_column("feedback_submissions", "auto_mode")

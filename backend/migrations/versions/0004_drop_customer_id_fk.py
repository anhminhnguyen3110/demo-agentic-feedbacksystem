"""drop feedback_submissions.customer_id FK

customer_id is the id the SUBMITTER claims, not a verified reference - the assessment
explicitly requires handling a submission whose customer_id doesn't match any real
customer (get_customer_profile returns found=false). A real FK constraint here 500s
on exactly that case instead of letting the agent handle it gracefully.
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("feedback_submissions_customer_id_fkey", "feedback_submissions", type_="foreignkey")


def downgrade() -> None:
    op.create_foreign_key(
        "feedback_submissions_customer_id_fkey",
        "feedback_submissions",
        "customers",
        ["customer_id"],
        ["id"],
    )

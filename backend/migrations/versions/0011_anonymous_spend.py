"""Retain monthly budget totals when personal call records are deleted."""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE llm_monthly_spend (
            month_start date PRIMARY KEY,
            cost_usd numeric NOT NULL CHECK (cost_usd >= 0)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE llm_monthly_spend")

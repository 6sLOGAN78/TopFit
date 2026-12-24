"""Who may see the admin dashboard, and whose activity is a test (D-09, D-10)."""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users ADD COLUMN role text NOT NULL DEFAULT 'user'
        CONSTRAINT users_role CHECK (role IN ('user','admin','tester'))
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN role")

"""Which jobs of a search its owner saw. Rows leave with the search log or the user."""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE job_impressions (
            search_log_id uuid NOT NULL REFERENCES search_logs(id) ON DELETE CASCADE,
            job_id bigint NOT NULL REFERENCES jobs(id),
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            position smallint NOT NULL CHECK (position > 0),
            seen_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (search_log_id, job_id)
        )
    """)
    op.execute("CREATE INDEX job_impressions_user ON job_impressions(user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE job_impressions")

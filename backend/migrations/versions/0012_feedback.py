"""Interaction history, current job state and private score cache."""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE interactions (
            id bigserial PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            job_id bigint NOT NULL REFERENCES jobs(id),
            action text NOT NULL CHECK (action IN ('save','unsave','skip','click','apply_click',
                'impression','thumbs_up','thumbs_down')),
            reason text CHECK (reason IN ('too_senior','wrong_location','wrong_stack',
                'job_closed','not_interested')),
            search_log_id uuid REFERENCES search_logs(id) ON DELETE SET NULL,
            position smallint CHECK (position > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK ((action='skip') = (reason IS NOT NULL))
        )
    """)
    op.execute("CREATE INDEX interactions_owner ON interactions(user_id, action, id DESC)")
    op.execute("CREATE INDEX interactions_search ON interactions(search_log_id)")
    op.execute("""
        CREATE TABLE job_state (
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            job_id bigint NOT NULL REFERENCES jobs(id),
            id bigint NOT NULL REFERENCES interactions(id) ON DELETE CASCADE,
            action text NOT NULL CHECK (action IN ('save','skip')),
            reason text,
            observed text[] NOT NULL,
            PRIMARY KEY(user_id,job_id)
        )
    """)
    op.execute("CREATE INDEX job_state_page ON job_state(user_id,action,id DESC)")
    op.execute("""
        CREATE TABLE rerank_cache (
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            job_id bigint NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
            cache_key text NOT NULL,
            relevance smallint NOT NULL CHECK (relevance BETWEEN 0 AND 3),
            expires_at timestamptz NOT NULL,
            PRIMARY KEY(user_id,job_id,cache_key)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE rerank_cache, job_state, interactions")

"""Undo for skips, and which feedback the stored vector covers."""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Wait for a running import, then hold off the next one. Updating every row beside it would
    # deadlock on row order. Reads continue.
    op.execute("LOCK TABLE jobs IN SHARE ROW EXCLUSIVE MODE")
    op.execute("""
        ALTER TABLE interactions DROP CONSTRAINT interactions_action_check,
        ADD CONSTRAINT interactions_action_check CHECK (action IN ('save','unsave','skip',
            'unskip','click','apply_click','impression','thumbs_up','thumbs_down'))
    """)
    op.execute("""
        ALTER TABLE user_profiles
        ADD COLUMN feedback_vector_version bigint NOT NULL DEFAULT 0,
        ADD COLUMN feedback_vector_model text
    """)
    # The TTL sweep now obeys expires_at. Until now nothing read it, and it was not updated when
    # a source changed posted_at, so an old value could close an open job early. The next sweep
    # fills it again from the current dates. Hacker News rows get theirs from the source.
    op.execute("UPDATE jobs SET expires_at = NULL WHERE expires_at IS NOT NULL AND source <> 'hn'")


def downgrade() -> None:
    op.execute("""
        ALTER TABLE user_profiles DROP COLUMN feedback_vector_version,
        DROP COLUMN feedback_vector_model
    """)
    op.execute("DELETE FROM interactions WHERE action='unskip'")
    op.execute("""
        ALTER TABLE interactions DROP CONSTRAINT interactions_action_check,
        ADD CONSTRAINT interactions_action_check CHECK (action IN ('save','unsave','skip',
            'click','apply_click','impression','thumbs_up','thumbs_down'))
    """)

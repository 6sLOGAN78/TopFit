"""Undo for skips, and which feedback the stored vector covers."""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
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

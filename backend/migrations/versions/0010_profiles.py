"""Owner-scoped resume text, reviewed profiles and ranking inputs."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE user_profiles (
            user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            resume_text text,
            profile jsonb NOT NULL DEFAULT '{}',
            preferences jsonb NOT NULL DEFAULT '{}',
            skills_unmapped jsonb NOT NULL DEFAULT '[]',
            profile_hash text,
            embedding vector(384),
            embedding_model text,
            feedback_vector vector(384),
            feedback_version bigint NOT NULL DEFAULT 0,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE user_profiles")

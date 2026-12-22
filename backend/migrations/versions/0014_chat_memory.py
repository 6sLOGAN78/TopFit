"""Chat conversations, messages and reversible memory effects."""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_FIELDS = (
    "'target_roles','cities','remote_types','employment_types','min_salary_inr_annual',"
    "'seniority','include_industries','exclude_industries','avoid_company_stages',"
    "'must_have_skills','disliked_companies'"
)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE conversations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT,
            summary TEXT,
            summary_through_message_id BIGINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX ix_conversations_user_updated ON conversations (user_id, updated_at DESC)"
    )
    op.execute("""
        CREATE TABLE messages (
            id BIGSERIAL PRIMARY KEY,
            conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('user','assistant','tool')),
            content TEXT NOT NULL,
            tool_calls JSONB,
            cited_job_ids BIGINT[] NOT NULL DEFAULT '{}',
            token_count INT,
            turn_key UUID,
            status TEXT NOT NULL DEFAULT 'complete'
                CHECK (status IN ('complete','interrupted','failed')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_messages_conversation ON messages (conversation_id, id)")
    op.execute("CREATE INDEX ix_messages_user ON messages (user_id)")
    op.execute("""
        CREATE UNIQUE INDEX uq_messages_turn ON messages (conversation_id, turn_key, role)
        WHERE turn_key IS NOT NULL
    """)
    op.execute("""
        CREATE TABLE user_memories (
            id BIGSERIAL PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('preference','dislike','fact','goal')),
            content TEXT NOT NULL,
            source_message_id BIGINT REFERENCES messages(id) ON DELETE SET NULL,
            superseded_by BIGINT REFERENCES user_memories(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX ix_user_memories_live ON user_memories (user_id, created_at DESC)
        WHERE superseded_by IS NULL
    """)
    # Safe: _FIELDS is a module-level constant of column names, not user input.
    # nosemgrep
    op.execute(f"""
        CREATE TABLE memory_effects (
            id BIGSERIAL PRIMARY KEY,
            memory_id BIGINT NOT NULL REFERENCES user_memories(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            field TEXT NOT NULL CHECK (field IN ({_FIELDS})),
            value_text TEXT,
            value_int BIGINT,
            value_key TEXT NOT NULL,
            overridden_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (memory_id, field, value_key),
            CHECK ((value_text IS NULL) <> (value_int IS NULL))
        )
    """)
    op.execute("CREATE INDEX ix_memory_effects_user ON memory_effects (user_id)")
    op.execute("""
        CREATE TABLE memory_source_guards (
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source_key TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, source_key)
        )
    """)


def downgrade() -> None:
    for table in (
        "memory_source_guards",
        "memory_effects",
        "user_memories",
        "messages",
        "conversations",
    ):
        # Safe: table comes from the fixed literal tuple above, not input.
        # nosemgrep
        op.execute(f"DROP TABLE {table}")

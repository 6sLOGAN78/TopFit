"""Invalidate in-process retrieval projections atomically with job changes."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE search_generation (
            singleton boolean PRIMARY KEY CHECK (singleton),
            revision uuid NOT NULL DEFAULT gen_random_uuid()
        )
    """)
    op.execute("INSERT INTO search_generation(singleton) VALUES (true)")
    op.execute("""
        CREATE FUNCTION invalidate_search_generation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO search_generation(singleton) VALUES (true)
            ON CONFLICT (singleton) DO UPDATE SET revision = excluded.revision;
            RETURN NULL;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER jobs_invalidate_search
        AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON jobs
        FOR EACH STATEMENT EXECUTE FUNCTION invalidate_search_generation()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER jobs_invalidate_search ON jobs")
    op.execute("DROP FUNCTION invalidate_search_generation()")
    op.execute("DROP TABLE search_generation")

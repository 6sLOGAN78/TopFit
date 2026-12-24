"""Email and password for accounts. Guests have neither."""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users ADD COLUMN email text, ADD COLUMN password_hash text,
        ADD CONSTRAINT users_credentials CHECK (
            CASE WHEN is_guest THEN email IS NULL AND password_hash IS NULL
            ELSE email IS NOT NULL AND password_hash IS NOT NULL END)
    """)
    op.execute("CREATE UNIQUE INDEX users_email ON users (email)")


def downgrade() -> None:
    # Accounts become guests: their sessions keep working, but nobody can log in again.
    op.execute("DROP INDEX users_email")
    op.execute("ALTER TABLE users DROP CONSTRAINT users_credentials")
    op.execute("UPDATE users SET is_guest=true WHERE NOT is_guest")
    op.execute("ALTER TABLE users DROP COLUMN email, DROP COLUMN password_hash")

"""Add chat_sessions.expires_at TTL and ingest_jobs progress columns.

Revision ID: 002_part4_session_ttl_and_job_progress
Revises: 001_initial_schema
Create Date: 2026-12-23
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "002_part4_session_ttl_and_job_progress"
down_revision: Union[str, None] = "001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ingest_jobs",
        sa.Column("total_urls", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "ingest_jobs",
        sa.Column("pages_skipped", sa.Integer(), server_default="0", nullable=False),
    )

    op.add_column(
        "chat_sessions",
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now() + interval '24 hours'"),
            nullable=False,
        ),
    )
    op.create_index("ix_chat_sessions_expires_at", "chat_sessions", ["expires_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chat_sessions_expires_at", table_name="chat_sessions")
    op.drop_column("chat_sessions", "expires_at")
    op.drop_column("ingest_jobs", "pages_skipped")
    op.drop_column("ingest_jobs", "total_urls")

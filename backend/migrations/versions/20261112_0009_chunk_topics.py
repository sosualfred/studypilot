"""Topic tagging (M-06): chunk_topics links chunks to course topics.

Written by hand. Additive only.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-12 23:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chunk_topics",
        sa.Column("chunk_id", sa.UUID(), nullable=False),
        sa.Column("topic_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("score", sa.REAL(), nullable=False),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["chunks.id"],
            name=op.f("fk_chunk_topics_chunk_id_chunks"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"],
            ["topics.id"],
            name=op.f("fk_chunk_topics_topic_id_topics"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_chunk_topics_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("chunk_id", "topic_id", name=op.f("pk_chunk_topics")),
    )
    op.create_index(op.f("ix_chunk_topics_topic_id"), "chunk_topics", ["topic_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_chunk_topics_topic_id"), table_name="chunk_topics")
    op.drop_table("chunk_topics")

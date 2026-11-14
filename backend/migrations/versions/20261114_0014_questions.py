"""Generated questions (M-10): questions with their keys and embeddings, question_topics, and
question_requests.

Written by hand from the models; test_schema compares the two. Additive only.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-14 13:00:00.000000+00:00
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FORMATS = (
    "format IN ('mcq', 'multi', 'tf', 'short', 'math', 'long', 'essay', 'code_trace', "
    "'code_write', 'uml')"
)
DIFFICULTIES = "difficulty IN ('recall', 'apply', 'analyze')"


def _timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)
        for name in ("created_at", "updated_at")
    ]


def _fk(table: str, column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        [f"{target}.id"],
        name=op.f(f"fk_{table}_{column}_{target}"),
        ondelete=ondelete,
    )


def upgrade() -> None:
    op.create_table(
        "questions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("course_id", sa.UUID(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("difficulty", sa.Text(), nullable=False),
        sa.Column("item", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("answer_key", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("structural_signature", sa.Text(), nullable=False),
        sa.Column("stem_mask_hash", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(768), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("verification", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("verified_by", sa.Text(), nullable=True),
        sa.Column("difficulty_rating", sa.Integer(), nullable=False),
        sa.Column("source_chunk_ids", postgresql.ARRAY(sa.UUID()), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(FORMATS, name=op.f("ck_questions_format")),
        sa.CheckConstraint(DIFFICULTIES, name=op.f("ck_questions_difficulty")),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'quarantined', 'flagged', 'retired')",
            name=op.f("ck_questions_status"),
        ),
        sa.CheckConstraint(
            "verified_by IN ('verifier', 'user')", name=op.f("ck_questions_verified_by")
        ),
        _fk("questions", "course_id", "courses", "CASCADE"),
        _fk("questions", "user_id", "users", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_questions")),
    )
    op.create_index(
        op.f("ix_questions_user_id_course_id_status"),
        "questions",
        ["user_id", "course_id", "status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_questions_user_id_stem_mask_hash"),
        "questions",
        ["user_id", "stem_mask_hash"],
        unique=False,
    )
    op.create_table(
        "question_topics",
        sa.Column("question_id", sa.UUID(), nullable=False),
        sa.Column("topic_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("weight", sa.REAL(), nullable=False),
        _fk("question_topics", "question_id", "questions", "CASCADE"),
        _fk("question_topics", "topic_id", "topics", "CASCADE"),
        _fk("question_topics", "user_id", "users", "CASCADE"),
        sa.PrimaryKeyConstraint("question_id", "topic_id", name=op.f("pk_question_topics")),
    )
    op.create_index(
        op.f("ix_question_topics_topic_id"), "question_topics", ["topic_id"], unique=False
    )
    op.create_table(
        "question_requests",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("course_id", sa.UUID(), nullable=False),
        sa.Column("topic_id", sa.UUID(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("difficulty", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("chunk_ids", postgresql.ARRAY(sa.UUID()), nullable=False),
        sa.Column("question_id", sa.UUID(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(FORMATS, name=op.f("ck_question_requests_format")),
        sa.CheckConstraint(DIFFICULTIES, name=op.f("ck_question_requests_difficulty")),
        sa.CheckConstraint(
            "status IN ('generating', 'ready', 'failed')",
            name=op.f("ck_question_requests_status"),
        ),
        _fk("question_requests", "course_id", "courses", "CASCADE"),
        _fk("question_requests", "question_id", "questions", "SET NULL"),
        _fk("question_requests", "topic_id", "topics", "CASCADE"),
        _fk("question_requests", "user_id", "users", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_question_requests")),
    )
    op.create_index(
        op.f("ix_question_requests_topic_id_created_at"),
        "question_requests",
        ["topic_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_question_requests_topic_id_created_at"), table_name="question_requests")
    op.drop_table("question_requests")
    op.drop_index(op.f("ix_question_topics_topic_id"), table_name="question_topics")
    op.drop_table("question_topics")
    op.drop_index(op.f("ix_questions_user_id_stem_mask_hash"), table_name="questions")
    op.drop_index(op.f("ix_questions_user_id_course_id_status"), table_name="questions")
    op.drop_table("questions")

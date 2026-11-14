"""One note per topic (M-26): topic_notes replaces course_notes. Each course doc is split at its
topic headings, so each section becomes its topic's note.

Written by hand. A section keeps its content, at version 1. Its topic heading goes: a note's
title is its topic. Downgrade is lossy, as 0015's is: it drops the topic notes.

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-14 20:00:00.000000+00:00
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from uuid_utils.compat import uuid7

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

Node = dict[str, Any]


def split(content: list[Node], topics: list[str]) -> dict[str, list[Node]]:
    """A course doc's top-level nodes by topic. A heading that carries one of the course's
    topics (`topics`, in display order) starts or continues that topic's section and goes.
    Nodes before the first such heading join the first section, or the first topic when the
    doc has none. A heading for a deleted topic stays, as a plain heading in its section."""
    sections: dict[str, list[Node]] = {}
    loose: list[Node] = []
    current = loose
    for node in content:
        topic = (node.get("attrs") or {}).get("topicId")
        if node.get("type") == "heading" and topic in topics:
            current = sections.setdefault(topic, [])
        else:
            current.append(node)
    if loose:
        # A course with no topics left has nowhere to keep them: IndexError stops the migration.
        first = next(iter(sections), None) or topics[0]
        sections[first] = loose + sections.get(first, [])
    return sections


def timestamps() -> list[sa.Column[Any]]:
    return [
        sa.Column(
            name,
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        )
        for name in ("created_at", "updated_at")
    ]


def upgrade() -> None:
    op.create_table(
        "topic_notes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("topic_id", sa.UUID(), nullable=False),
        sa.Column("doc", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        *timestamps(),
        sa.ForeignKeyConstraint(
            ["topic_id"],
            ["topics.id"],
            name=op.f("fk_topic_notes_topic_id_topics"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_topic_notes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topic_notes")),
        sa.UniqueConstraint("user_id", "topic_id", name=op.f("uq_topic_notes_user_id_topic_id")),
    )
    bind = op.get_bind()
    docs = bind.execute(
        sa.text("SELECT user_id, course_id, doc::text, updated_at FROM course_notes")
    ).all()
    for user_id, course_id, doc, updated_at in docs:
        topics = bind.scalars(
            sa.text(
                "SELECT id::text FROM topics WHERE course_id = :course_id "
                "ORDER BY week NULLS LAST, position, name"  # courses.service.TOPIC_ORDER
            ),
            {"course_id": course_id},
        ).all()
        for topic_id, nodes in split(json.loads(doc).get("content", []), list(topics)).items():
            bind.execute(
                sa.text(
                    "INSERT INTO topic_notes (id, user_id, topic_id, doc, version, updated_at) "
                    "VALUES (:id, :user_id, :topic_id, CAST(:doc AS jsonb), 1, :updated_at)"
                ),
                {
                    "id": uuid7(),
                    "user_id": user_id,
                    "topic_id": topic_id,
                    "doc": json.dumps({"type": "doc", "content": nodes or [{"type": "paragraph"}]}),
                    "updated_at": updated_at,
                },
            )
    op.drop_table("course_notes")


def downgrade() -> None:
    op.create_table(
        "course_notes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("course_id", sa.UUID(), nullable=False),
        sa.Column("doc", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        *timestamps(),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_course_notes_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_course_notes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_course_notes")),
        sa.UniqueConstraint("user_id", "course_id", name=op.f("uq_course_notes_user_id_course_id")),
    )
    op.drop_table("topic_notes")

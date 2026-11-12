"""Materials (M-04): materials.

Reviewed by hand after autogenerate. Additive only.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-12 16:34:35.330109+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "materials",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("course_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("assignment_status", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("mime", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("parser_version", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(kind = 'assignment') = (assignment_status IS NOT NULL)",
            name=op.f("ck_materials_assignment_has_status"),
        ),
        sa.CheckConstraint(
            "assignment_status IN ('active', 'submitted')",
            name=op.f("ck_materials_assignment_status"),
        ),
        sa.CheckConstraint(
            "kind IN ('lecture', 'notes', 'assignment', 'past_exam', 'worked_example', 'outline', 'reading', 'other')",
            name=op.f("ck_materials_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('uploaded', 'ingesting', 'indexed', 'failed')",
            name=op.f("ck_materials_status"),
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_materials_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_materials_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_materials")),
    )
    op.create_index(
        op.f("ix_materials_user_id_course_id_created_at"),
        "materials",
        ["user_id", "course_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_materials_user_id_course_id_created_at"), table_name="materials")
    op.drop_table("materials")

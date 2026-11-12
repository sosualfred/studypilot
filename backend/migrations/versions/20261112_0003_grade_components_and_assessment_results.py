"""Grading schemes and results (M-01): grade_components and assessment_results.

Reviewed by hand after autogenerate. Additive only.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-12 12:19:13.201181+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "grade_components",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("course_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("weight_pct", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("item_count", sa.Integer(), server_default="1", nullable=False),
        sa.Column("drop_lowest", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_bonus", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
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
            "kind IN ('assignment', 'quiz', 'lab', 'midterm', 'final', 'project', 'participation', 'presentation', 'other')",
            name=op.f("ck_grade_components_kind"),
        ),
        sa.CheckConstraint(
            "drop_lowest >= 0 AND drop_lowest < item_count",
            name=op.f("ck_grade_components_drop_lowest"),
        ),
        sa.CheckConstraint("item_count >= 1", name=op.f("ck_grade_components_item_count")),
        sa.CheckConstraint("weight_pct >= 0", name=op.f("ck_grade_components_weight_pct")),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_grade_components_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_grade_components_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grade_components")),
    )
    op.create_table(
        "assessment_results",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("course_id", sa.UUID(), nullable=False),
        sa.Column("component_id", sa.UUID(), nullable=False),
        sa.Column("item_index", sa.Integer(), nullable=False),
        sa.Column("item_label", sa.Text(), nullable=True),
        sa.Column("score", sa.Numeric(precision=8, scale=3), nullable=False),
        sa.Column("max_score", sa.Numeric(precision=8, scale=3), nullable=False),
        sa.Column("source", sa.Text(), server_default="manual", nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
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
            "source IN ('manual', 'graded_exam', 'import')",
            name=op.f("ck_assessment_results_source"),
        ),
        sa.CheckConstraint("item_index >= 1", name=op.f("ck_assessment_results_item_index")),
        sa.CheckConstraint("max_score > 0", name=op.f("ck_assessment_results_max_score")),
        sa.CheckConstraint("score >= 0", name=op.f("ck_assessment_results_score")),
        sa.ForeignKeyConstraint(
            ["component_id"],
            ["grade_components.id"],
            name=op.f("fk_assessment_results_component_id_grade_components"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_assessment_results_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_assessment_results_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assessment_results")),
        sa.UniqueConstraint(
            "component_id", "item_index", name=op.f("uq_assessment_results_component_id_item_index")
        ),
    )


def downgrade() -> None:
    op.drop_table("assessment_results")
    op.drop_table("grade_components")

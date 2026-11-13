"""A capture made from a course material (M-21) names it: captures.material_id.

Written by hand. Additive. Material captures made before the column get it from their
idempotency key, `material:{id}`.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-13 11:30:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("captures", sa.Column("material_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_captures_material_id_materials"),
        "captures",
        "materials",
        ["material_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        """
        UPDATE captures c SET material_id = m.id
        FROM materials m
        WHERE c.idempotency_key = 'material:' || m.id::text AND c.user_id = m.user_id
        """
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_captures_material_id_materials"), "captures", type_="foreignkey")
    op.drop_column("captures", "material_id")

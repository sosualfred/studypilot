"""Credit runway (M-03): credit_balances.

Reviewed by hand after autogenerate. Additive only.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-12 16:05:24.410352+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "credit_balances",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("starting_usd", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('anthropic', 'google')", name=op.f("ck_credit_balances_provider")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_credit_balances_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credit_balances")),
    )
    op.create_index(
        op.f("ix_credit_balances_user_id_provider_as_of"),
        "credit_balances",
        ["user_id", "provider", "as_of"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_credit_balances_user_id_provider_as_of"), table_name="credit_balances")
    op.drop_table("credit_balances")

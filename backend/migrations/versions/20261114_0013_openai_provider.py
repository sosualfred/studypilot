"""OpenAI as a model provider (M-10, ARCHITECTURE.md ADR-009): ai_runs may record it.

Written by hand. Widens one CHECK constraint, so the upgrade cannot fail on existing rows. The
downgrade fails while an OpenAI run is recorded, rather than delete it.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-14 12:00:00.000000+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _check(values: str) -> None:
    name = op.f("ck_ai_runs_provider")
    op.drop_constraint(name, "ai_runs", type_="check")
    op.create_check_constraint(name, "ai_runs", f"provider IN ({values})")


def upgrade() -> None:
    _check("'anthropic', 'google', 'openai', 'local'")


def downgrade() -> None:
    _check("'anthropic', 'google', 'local'")

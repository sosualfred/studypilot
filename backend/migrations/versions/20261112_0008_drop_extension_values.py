"""Drop the Chrome extension's capture kinds and event actor (ARCHITECTURE.md ADR-015).

Written by hand. Narrows two CHECK constraints. Nothing ever wrote these values; a row that had
one would make the upgrade fail, not lose data.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-12 22:00:00.000000+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _check(table: str, column: str, values: str) -> None:
    name = op.f(f"ck_{table}_{column}")
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, f"{column} IN ({values})")


def upgrade() -> None:
    _check("captures", "kind", "'image', 'pdf', 'text'")
    _check("events", "actor", "'user', 'system', 'ics', 'calendar'")


def downgrade() -> None:
    _check(
        "captures", "kind", "'image', 'pdf', 'text', 'ext_selection', 'ext_page', 'ext_screenshot'"
    )
    _check("events", "actor", "'user', 'system', 'extension', 'ics', 'calendar'")

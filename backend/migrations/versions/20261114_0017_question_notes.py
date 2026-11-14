"""Questions from notes (M-27): questions.source_note_text, the student's notes a question cites,
as the generator saw them.

Written by hand. Additive only.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-14 22:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("questions", sa.Column("source_note_text", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("questions", "source_note_text")

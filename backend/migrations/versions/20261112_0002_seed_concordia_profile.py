"""Seed the built-in Concordia institution profile from config/institutions/concordia.yaml.

Data migration with an idempotent upsert. A later change to the YAML needs a new revision that
re-runs `upsert_profile`.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-12
"""

import json
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
import yaml
from alembic import op
from uuid_utils.compat import uuid7

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROFILE = Path(__file__).resolve().parents[2] / "config" / "institutions" / "concordia.yaml"


def upsert_profile(path: Path) -> None:
    data = yaml.safe_load(path.read_text())
    op.get_bind().execute(
        sa.text(
            """
            INSERT INTO institution_profiles
                (id, user_id, key, name, grading_scale, default_cutoffs, time_management,
                 default_timezone, terms)
            VALUES (:id, NULL, :key, :name, CAST(:grading_scale AS jsonb),
                    CAST(:default_cutoffs AS jsonb), CAST(:time_management AS jsonb),
                    :default_timezone, CAST(:terms AS jsonb))
            ON CONFLICT (user_id, key) DO UPDATE SET
                name = EXCLUDED.name,
                grading_scale = EXCLUDED.grading_scale,
                default_cutoffs = EXCLUDED.default_cutoffs,
                time_management = EXCLUDED.time_management,
                default_timezone = EXCLUDED.default_timezone,
                terms = EXCLUDED.terms
            """
        ),
        {
            "id": uuid7(),
            "key": data["key"],
            "name": data["name"],
            "default_timezone": data["default_timezone"],
            **{
                k: json.dumps(data[k])
                for k in ("grading_scale", "default_cutoffs", "time_management", "terms")
            },
        },
    )


def upgrade() -> None:
    upsert_profile(PROFILE)


def downgrade() -> None:
    op.execute("DELETE FROM institution_profiles WHERE user_id IS NULL AND key = 'concordia'")

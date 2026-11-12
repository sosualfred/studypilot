"""Baseline: extensions and Phase 0 tables.

Reviewed by hand after autogenerate (DATA_MODEL.md 12).

Revision ID: 0001
Revises:
Create Date: 2026-11-12 04:39:40.747851+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


EXTENSIONS = ("vector", "citext", "pg_trgm")


def upgrade() -> None:
    for ext in EXTENSIONS:
        op.execute(f"CREATE EXTENSION IF NOT EXISTS {ext}")
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("timezone", sa.Text(), server_default="America/Toronto", nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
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
            "status IN ('active', 'disabled', 'deleted')", name=op.f("ck_users_status")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "ai_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("feature", sa.Text(), nullable=False),
        sa.Column("agent", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("cache_write_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("web_search_requests", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("batch", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column(
            "guardrail_flags",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("workflow_id", sa.Text(), nullable=True),
        sa.Column("trace_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('anthropic', 'google', 'local')", name=op.f("ck_ai_runs_provider")
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'error', 'blocked_budget', 'validation_failed')",
            name=op.f("ck_ai_runs_status"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_ai_runs_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_runs")),
    )
    op.create_index(
        op.f("ix_ai_runs_user_id_created_at"), "ai_runs", ["user_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_ai_runs_user_id_feature_created_at"),
        "ai_runs",
        ["user_id", "feature", "created_at"],
        unique=False,
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column(
            "data",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_audit_log_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
    )
    op.create_index(
        op.f("ix_audit_log_user_id_created_at"),
        "audit_log",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "budgets",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("feature", sa.Text(), nullable=False),
        sa.Column("limit_usd", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "spent_usd",
            sa.Numeric(precision=12, scale=6),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("threshold_emitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exhausted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_budgets_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "month", "feature", name=op.f("pk_budgets")),
    )
    op.create_table(
        "calendar_links",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("study_calendar_id", sa.Text(), nullable=True),
        sa.Column(
            "busy_calendar_ids",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{primary}'"),
            nullable=False,
        ),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'needs_reconnect', 'disconnected')",
            name=op.f("ck_calendar_links_status"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_calendar_links_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_calendar_links")),
    )
    op.create_table(
        "events",
        sa.Column("event_id", sa.UUID(), nullable=False),
        sa.Column("global_seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("aggregate_type", sa.Text(), nullable=False),
        sa.Column("aggregate_id", sa.UUID(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("causation_id", sa.UUID(), nullable=True),
        sa.Column("correlation_id", sa.UUID(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "actor IN ('user', 'system', 'extension', 'ics', 'calendar')",
            name=op.f("ck_events_actor"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_events_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_events")),
        sa.UniqueConstraint("global_seq", name=op.f("uq_events_global_seq")),
    )
    op.create_index(
        op.f("ix_events_aggregate_type_aggregate_id_global_seq"),
        "events",
        ["aggregate_type", "aggregate_id", "global_seq"],
        unique=False,
    )
    op.create_index(
        op.f("ix_events_type_global_seq"), "events", ["type", "global_seq"], unique=False
    )
    op.create_index(
        "ix_events_undispatched",
        "events",
        ["global_seq"],
        unique=False,
        postgresql_where=sa.text("dispatched_at IS NULL"),
    )
    op.create_index(
        op.f("ix_events_user_id_global_seq"), "events", ["user_id", "global_seq"], unique=False
    )
    op.create_table(
        "identities",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=True),
        sa.Column("email_verified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("provider IN ('google')", name=op.f("ck_identities_provider")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_identities_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_identities")),
        sa.UniqueConstraint("provider", "subject", name=op.f("uq_identities_provider_subject")),
    )
    op.create_table(
        "institution_profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("grading_scale", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("default_cutoffs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("time_management", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("default_timezone", sa.Text(), nullable=False),
        sa.Column(
            "terms",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_institution_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_institution_profiles")),
        sa.UniqueConstraint(
            "user_id",
            "key",
            name=op.f("uq_institution_profiles_user_id_key"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "oauth_credentials",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("refresh_token_ct", sa.LargeBinary(), nullable=False),
        sa.Column("refresh_token_nonce", sa.LargeBinary(), nullable=False),
        sa.Column("access_token_ct", sa.LargeBinary(), nullable=True),
        sa.Column("access_token_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("access_token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("key_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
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
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("provider IN ('google')", name=op.f("ck_oauth_credentials_provider")),
        sa.CheckConstraint("purpose IN ('calendar')", name=op.f("ck_oauth_credentials_purpose")),
        sa.CheckConstraint(
            "status IN ('active', 'needs_reconnect', 'revoked')",
            name=op.f("ck_oauth_credentials_status"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_oauth_credentials_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oauth_credentials")),
        sa.UniqueConstraint(
            "user_id",
            "provider",
            "purpose",
            name=op.f("uq_oauth_credentials_user_id_provider_purpose"),
        ),
    )
    op.create_table(
        "oauth_states",
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("nonce", sa.Text(), nullable=False),
        sa.Column("code_verifier", sa.Text(), nullable=False),
        sa.Column("browser_binding_hash", sa.LargeBinary(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("next_path", sa.Text(), server_default="/", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "purpose IN ('login', 'calendar')", name=op.f("ck_oauth_states_purpose")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_oauth_states_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("state", name=op.f("pk_oauth_states")),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("csrf_token_hash", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idle_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("absolute_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_sessions_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_sessions_token_hash")),
    )
    op.create_index(
        op.f("ix_sessions_user_id_revoked_at"), "sessions", ["user_id", "revoked_at"], unique=False
    )
    op.create_table(
        "user_settings",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "quiet_hours",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text('\'{"start": "23:00", "end": "07:00"}\''),
            nullable=False,
        ),
        sa.Column("max_daily_minutes", sa.Integer(), server_default=sa.text("180"), nullable=False),
        sa.Column("session_minutes", sa.Integer(), server_default=sa.text("45"), nullable=False),
        sa.Column("reminder_minutes", sa.Integer(), server_default=sa.text("10"), nullable=False),
        sa.Column(
            "style",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text('\'{"concise": true, "avoid_em_dashes": true}\''),
            nullable=False,
        ),
        sa.Column(
            "desired_retention",
            sa.Numeric(precision=3, scale=2),
            server_default=sa.text("0.90"),
            nullable=False,
        ),
        sa.Column("ics_auto_confirm", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "session_minutes BETWEEN 25 AND 50", name=op.f("ck_user_settings_session_minutes")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_settings_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_settings")),
    )
    op.create_table(
        "courses",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("institution_profile_id", sa.UUID(), nullable=False),
        sa.Column("code", postgresql.CITEXT(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("term", sa.Text(), nullable=False),
        sa.Column("credits", sa.Numeric(precision=3, scale=1), nullable=True),
        sa.Column("target_letter", sa.Text(), nullable=True),
        sa.Column("ai_policy", sa.Text(), server_default="unknown", nullable=False),
        sa.Column("ai_policy_text", sa.Text(), nullable=True),
        sa.Column("letter_cutoffs", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("rounding_rule", sa.Text(), server_default="none", nullable=False),
        sa.Column("allowed_aids", sa.Text(), nullable=True),
        sa.Column("color", sa.Text(), nullable=True),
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
            "ai_policy IN ('allowed', 'limited', 'prohibited', 'unknown')",
            name=op.f("ck_courses_ai_policy"),
        ),
        sa.CheckConstraint(
            "rounding_rule IN ('none', 'nearest_int', 'half_up_1dp')",
            name=op.f("ck_courses_rounding_rule"),
        ),
        sa.ForeignKeyConstraint(
            ["institution_profile_id"],
            ["institution_profiles.id"],
            name=op.f("fk_courses_institution_profile_id_institution_profiles"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_courses_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_courses")),
        sa.UniqueConstraint("user_id", "code", "term", name=op.f("uq_courses_user_id_code_term")),
    )
    op.create_table(
        "captures",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("course_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=True),
        sa.Column("mime", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("text_content", sa.Text(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("nothing_found_reason", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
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
            "kind IN ('image', 'pdf', 'text', 'ext_selection', 'ext_page', 'ext_screenshot')",
            name=op.f("ck_captures_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('received', 'extracting', 'extracted', 'failed')",
            name=op.f("ck_captures_status"),
        ),
        sa.CheckConstraint(
            "length(text_content) <= 50000", name=op.f("ck_captures_text_content_length")
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_captures_course_id_courses"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_captures_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_captures")),
    )
    op.create_index(
        "uq_captures_user_id_idempotency_key",
        "captures",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_table(
        "academic_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("course_id", sa.UUID(), nullable=True),
        sa.Column("capture_id", sa.UUID(), nullable=True),
        sa.Column("ics_feed_id", sa.UUID(), nullable=True),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("all_day", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("weight_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("supersedes_id", sa.UUID(), nullable=True),
        sa.Column("possible_duplicate_of", sa.UUID(), nullable=True),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("source", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "field_confidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("ambiguity", sa.Text(), nullable=True),
        sa.Column("ics_uid", sa.Text(), nullable=True),
        sa.Column("calendar_mirror", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("gcal_event_id", sa.Text(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('candidate', 'confirmed', 'rejected', 'cancelled')",
            name=op.f("ck_academic_events_status"),
        ),
        sa.CheckConstraint(
            "type IN ('exam', 'midterm', 'quiz', 'assignment', 'project', 'lab', 'presentation', 'deadline', 'other')",
            name=op.f("ck_academic_events_type"),
        ),
        sa.CheckConstraint(
            "due_at IS NOT NULL OR start_at IS NOT NULL", name=op.f("ck_academic_events_has_date")
        ),
        sa.CheckConstraint(
            "weight_pct BETWEEN 0 AND 100", name=op.f("ck_academic_events_weight_pct")
        ),
        sa.ForeignKeyConstraint(
            ["capture_id"],
            ["captures.id"],
            name=op.f("fk_academic_events_capture_id_captures"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_academic_events_course_id_courses"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["possible_duplicate_of"],
            ["academic_events.id"],
            name=op.f("fk_academic_events_possible_duplicate_of_academic_events"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_id"],
            ["academic_events.id"],
            name=op.f("fk_academic_events_supersedes_id_academic_events"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_academic_events_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_events")),
    )
    op.create_index(
        op.f("ix_academic_events_user_id_fingerprint"),
        "academic_events",
        ["user_id", "fingerprint"],
        unique=False,
    )
    op.create_index(
        "ix_academic_events_user_id_status_when",
        "academic_events",
        ["user_id", "status", sa.literal_column("coalesce(due_at, start_at)")],
        unique=False,
    )
    op.create_index(
        "uq_academic_events_user_id_ics_feed_id_ics_uid",
        "academic_events",
        ["user_id", "ics_feed_id", "ics_uid"],
        unique=True,
        postgresql_where=sa.text("ics_uid IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_academic_events_user_id_ics_feed_id_ics_uid",
        table_name="academic_events",
        postgresql_where=sa.text("ics_uid IS NOT NULL"),
    )
    op.drop_index("ix_academic_events_user_id_status_when", table_name="academic_events")
    op.drop_index(op.f("ix_academic_events_user_id_fingerprint"), table_name="academic_events")
    op.drop_table("academic_events")
    op.drop_index(
        "uq_captures_user_id_idempotency_key",
        table_name="captures",
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.drop_table("captures")
    op.drop_table("courses")
    op.drop_table("user_settings")
    op.drop_index(op.f("ix_sessions_user_id_revoked_at"), table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("oauth_states")
    op.drop_table("oauth_credentials")
    op.drop_table("institution_profiles")
    op.drop_table("identities")
    op.drop_index(op.f("ix_events_user_id_global_seq"), table_name="events")
    op.drop_index(
        "ix_events_undispatched",
        table_name="events",
        postgresql_where=sa.text("dispatched_at IS NULL"),
    )
    op.drop_index(op.f("ix_events_type_global_seq"), table_name="events")
    op.drop_index(op.f("ix_events_aggregate_type_aggregate_id_global_seq"), table_name="events")
    op.drop_table("events")
    op.drop_table("calendar_links")
    op.drop_table("budgets")
    op.drop_index(op.f("ix_audit_log_user_id_created_at"), table_name="audit_log")
    op.drop_table("audit_log")
    op.drop_index(op.f("ix_ai_runs_user_id_feature_created_at"), table_name="ai_runs")
    op.drop_index(op.f("ix_ai_runs_user_id_created_at"), table_name="ai_runs")
    op.drop_table("ai_runs")
    op.drop_table("users")
    for ext in reversed(EXTENSIONS):
        op.execute(f"DROP EXTENSION IF EXISTS {ext}")

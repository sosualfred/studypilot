"""Auth and settings tables (DATA_MODEL.md 2)."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import CITEXT, INET
from sqlalchemy.orm import Mapped, mapped_column

from studypilot.auth.schemas import QuietHours, StyleSettings
from studypilot.core.db import (
    PK,
    Base,
    CreatedAt,
    PydanticJSON,
    StrEnumType,
    UpdatedAt,
    UserId,
    enum_check,
)


class UserStatus(StrEnum):
    active = "active"
    disabled = "disabled"
    deleted = "deleted"


class Provider(StrEnum):
    google = "google"


class OAuthPurpose(StrEnum):
    login = "login"
    calendar = "calendar"


class CredentialPurpose(StrEnum):
    calendar = "calendar"


class CredentialStatus(StrEnum):
    active = "active"
    needs_reconnect = "needs_reconnect"
    revoked = "revoked"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (enum_check("status", UserStatus),)

    id: Mapped[PK]
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    display_name: Mapped[str | None]
    timezone: Mapped[str] = mapped_column(server_default="America/Toronto")
    status: Mapped[UserStatus] = mapped_column(StrEnumType(UserStatus), server_default="active")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class Identity(Base):
    __tablename__ = "identities"
    __table_args__ = (UniqueConstraint("provider", "subject"), enum_check("provider", Provider))

    id: Mapped[PK]
    user_id: Mapped[UserId]
    provider: Mapped[Provider] = mapped_column(StrEnumType(Provider))
    subject: Mapped[str]  # OIDC sub; never key an account by email
    email: Mapped[str | None] = mapped_column(CITEXT)
    email_verified: Mapped[bool] = mapped_column(server_default=false())
    last_login_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]


class UserSession(Base):
    __tablename__ = "sessions"
    __table_args__ = (Index(None, "user_id", "revoked_at"),)

    id: Mapped[PK]
    user_id: Mapped[UserId]
    token_hash: Mapped[bytes] = mapped_column(unique=True)  # sha256 of the cookie value
    csrf_token_hash: Mapped[bytes]
    created_at: Mapped[CreatedAt]
    last_seen_at: Mapped[datetime]
    idle_expires_at: Mapped[datetime]
    absolute_expires_at: Mapped[datetime]
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None]
    revoked_at: Mapped[datetime | None]
    revoked_reason: Mapped[str | None]


class OAuthState(Base):
    """Short-lived login and calendar-connect handshakes."""

    __tablename__ = "oauth_states"
    __table_args__ = (enum_check("purpose", OAuthPurpose),)

    state: Mapped[str] = mapped_column(primary_key=True)
    purpose: Mapped[OAuthPurpose] = mapped_column(StrEnumType(OAuthPurpose))
    nonce: Mapped[str]
    code_verifier: Mapped[str]  # PKCE
    browser_binding_hash: Mapped[bytes]  # sha256 of the __Host-sp_oauth cookie
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    next_path: Mapped[str] = mapped_column(server_default="/")
    created_at: Mapped[CreatedAt]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class OAuthCredential(Base):
    __tablename__ = "oauth_credentials"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", "purpose"),
        enum_check("provider", Provider),
        enum_check("purpose", CredentialPurpose),
        enum_check("status", CredentialStatus),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    provider: Mapped[Provider] = mapped_column(StrEnumType(Provider))
    purpose: Mapped[CredentialPurpose] = mapped_column(StrEnumType(CredentialPurpose))
    scopes: Mapped[list[str]]
    refresh_token_ct: Mapped[bytes]
    refresh_token_nonce: Mapped[bytes]
    access_token_ct: Mapped[bytes | None]
    access_token_nonce: Mapped[bytes | None]
    access_token_expires_at: Mapped[datetime | None]
    key_id: Mapped[str]
    status: Mapped[CredentialStatus] = mapped_column(
        StrEnumType(CredentialStatus), server_default="active"
    )
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
    revoked_at: Mapped[datetime | None]


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index(None, "user_id", "created_at"),)

    id: Mapped[PK]
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str]  # sign_in, sign_in_denied, sign_out, calendar_connected, ...
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None]
    data: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    created_at: Mapped[CreatedAt]


class UserSettings(Base):
    __tablename__ = "user_settings"
    __table_args__ = (CheckConstraint("session_minutes BETWEEN 25 AND 50", name="session_minutes"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    quiet_hours: Mapped[QuietHours] = mapped_column(
        PydanticJSON(QuietHours), server_default=text("""'{"start": "23:00", "end": "07:00"}'""")
    )
    max_daily_minutes: Mapped[int] = mapped_column(server_default=text("180"))
    session_minutes: Mapped[int] = mapped_column(server_default=text("45"))
    reminder_minutes: Mapped[int] = mapped_column(server_default=text("10"))
    style: Mapped[StyleSettings] = mapped_column(
        PydanticJSON(StyleSettings),
        server_default=text("""'{"concise": true, "avoid_em_dashes": true}'"""),
    )
    desired_retention: Mapped[Decimal] = mapped_column(Numeric(3, 2), server_default=text("0.90"))
    ics_auto_confirm: Mapped[bool] = mapped_column(server_default=true())
    updated_at: Mapped[UpdatedAt]

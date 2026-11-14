"""Application errors, rendered by the API as RFC 9457 problem+json (API.md 2)."""

from collections.abc import Mapping
from typing import ClassVar, TypedDict


class FieldError(TypedDict):
    field: str
    message: str


class AppError(Exception):
    status: ClassVar[int] = 500
    code: ClassVar[str] = "internal_error"
    title: ClassVar[str] = "Internal server error"

    def __init__(
        self,
        detail: str | None = None,
        *,
        errors: list[FieldError] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail
        self.errors = errors or []
        self.headers = dict(headers or {})


class Unauthenticated(AppError):
    status, code, title = 401, "unauthenticated", "Unauthenticated"


class ReauthRequired(AppError):
    status, code, title = 401, "reauth_required", "Sign in again"


class NotAllowed(AppError):
    status, code, title = 403, "not_allowed", "Not allowed"


class CsrfFailed(AppError):
    status, code, title = 403, "csrf_failed", "CSRF check failed"


class NotFound(AppError):
    status, code, title = 404, "not_found", "Not found"


class Conflict(AppError):
    status, code, title = 409, "conflict", "Conflict"


class AttemptRequired(Conflict):
    code, title = "attempt_required", "Attempt required"


class HintSequence(Conflict):
    code, title = "hint_sequence", "Hint out of sequence"


class VersionConflict(Conflict):
    code, title = "version_conflict", "Changed elsewhere"


class CalendarNotConnected(Conflict):
    code, title = "calendar_not_connected", "Calendar not connected"


class BudgetExhausted(AppError):
    status, code, title = 402, "budget_exhausted", "AI budget exhausted"


class PayloadTooLarge(AppError):
    status, code, title = 413, "payload_too_large", "Payload too large"


class UnsupportedMediaType(AppError):
    status, code, title = 415, "unsupported_media_type", "Unsupported media type"


class ValidationFailed(AppError):
    status, code, title = 422, "validation_error", "Validation error"


class RateLimited(AppError):
    status, code, title = 429, "rate_limited", "Too many requests"


class UpstreamUnavailable(AppError):
    status, code, title = 503, "upstream_unavailable", "Upstream unavailable"

"""structlog JSON logs with request, user, workflow and event context, plus secret redaction.

Bind context with `structlog.contextvars.bind_contextvars(user_id=...)` (or `bound_contextvars`).
"""

import logging
import re
import sys
from collections.abc import MutableMapping
from typing import Any, cast

import structlog

REDACTED = "[REDACTED]"
_WORDS = r"token|secret|password|authorization|cookie|code_verifier|refresh"
_SENSITIVE_KEY = re.compile(_WORDS, re.IGNORECASE)
# `refresh_token=abc`, `"access_token": "abc"`, `Authorization: Bearer abc` inside free text.
_INLINE = re.compile(
    rf"(?P<key>[\w.-]*(?:{_WORDS})[\w.-]*[\"']?\s*[=:]\s*[\"']?)(?:Bearer\s+)?[^\s&,;\"'}}]+",
    re.IGNORECASE,
)
_BEARER = re.compile(r"\bBearer\s+[\w.~+/=-]+")


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return _BEARER.sub(f"Bearer {REDACTED}", _INLINE.sub(rf"\g<key>{REDACTED}", value))
    if isinstance(value, dict):
        return {
            k: REDACTED
            if _SENSITIVE_KEY.search(str(k)) and not isinstance(v, int | float | None)
            else _scrub(v)
            for k, v in cast("dict[Any, Any]", value).items()
        }
    if isinstance(value, list | tuple):
        return [_scrub(v) for v in cast("list[Any]", value)]
    return value


def redact(_logger: Any, _method: str, event_dict: MutableMapping[str, Any]) -> dict[str, Any]:
    """Drop values of sensitive keys (numbers such as token counts stay) and scrub free text."""
    return _scrub(dict(event_dict))


def configure_logging(level: str = "INFO", *, json: bool = True) -> None:
    """Route structlog and stdlib loggers (uvicorn, DBOS, httpx) through one redacting renderer."""
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    if json:
        shared.append(structlog.processors.format_exc_info)
    shared.append(redact)
    renderer: Any = structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
        )
    )
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    # The request middleware logs each request with its request_id (and without query strings).
    logging.getLogger("uvicorn.access").disabled = True
    # /api/ready inspects migrations on every probe; Alembic logs its context at INFO each time.
    logging.getLogger("alembic").setLevel(logging.WARNING)
    # httpx logs every request's full URL at INFO, and a signed link's query string is a credential.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # DBOS adds its own plain-text console handler only when its logger has none.
    dbos = logging.getLogger("dbos")
    dbos.handlers[:] = [handler]
    dbos.propagate = False

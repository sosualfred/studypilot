"""Request context: request ID, access log, security headers and a last-resort 500."""

import time

import structlog
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from studypilot.api.errors import internal_error
from studypilot.core.ids import new_id
from studypilot.events.outbox import correlation_id

log = structlog.get_logger("studypilot.api")

# Defaults for API responses; endpoints may override (file streaming sets its own CSP and caching).
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
}


class RequestContextMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware), so streaming responses and contextvars work."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = new_id()
        request_id = rid.hex
        correlation = correlation_id.set(rid)  # events emitted by this request share it
        status = 500
        started = time.perf_counter()
        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_headers)
            except Exception:
                log.exception("unhandled_error")
                if not response_started:
                    await internal_error(scope["path"])(scope, receive, send_with_headers)
            finally:
                correlation_id.reset(correlation)
                log.info(
                    "request",
                    method=scope["method"],
                    path=scope["path"],  # never the query string, which can carry OAuth codes
                    status=status,
                    duration_ms=round((time.perf_counter() - started) * 1000),
                )

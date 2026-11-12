"""RFC 9457 problem+json responses for every error path (API.md 2)."""

from collections.abc import Mapping, Sequence
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from studypilot.core.errors import AppError, FieldError, ValidationFailed


class ProblemFieldError(BaseModel):
    field: str
    message: str


class Problem(BaseModel):
    """The error body of every endpoint, for the OpenAPI document and the generated client."""

    type: str
    title: str
    status: int
    detail: str | None = None
    code: str
    instance: str
    errors: list[ProblemFieldError]


# Every route documents this instead of FastAPI's default 422 body. OpenAPI lists it under
# application/json; the responses are sent as application/problem+json.
PROBLEM_RESPONSES: dict[int | str, dict[str, object]] = {
    "default": {"model": Problem, "description": "RFC 9457 problem details"}
}


def problem(
    status: int,
    code: str,
    title: str,
    instance: str,
    detail: str | None = None,
    errors: Sequence[FieldError] = (),
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = {
        "type": f"/problems/{code}",
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
        "instance": instance,
        "errors": list(errors),
    }
    return JSONResponse(
        {k: v for k, v in body.items() if v is not None},
        status_code=status,
        headers=headers,
        media_type="application/problem+json",
    )


def internal_error(instance: str) -> JSONResponse:
    return problem(500, "internal_error", "Internal server error", instance)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        return problem(
            exc.status, exc.code, exc.title, request.url.path, exc.detail, exc.errors, exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        errors: list[FieldError] = []
        for e in exc.errors():
            loc = [str(p) for p in e["loc"]]
            field = ".".join(loc[1:] if loc[:1] == ["body"] else loc) or "body"
            errors.append({"field": field, "message": e["msg"]})
        err = ValidationFailed
        return problem(err.status, err.code, err.title, request.url.path, None, errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        phrase = HTTPStatus(exc.status_code).phrase  # 404 -> "Not Found" -> code "not_found"
        code = phrase.lower().replace(" ", "_").replace("-", "_")
        return problem(exc.status_code, code, phrase, request.url.path, headers=exc.headers)

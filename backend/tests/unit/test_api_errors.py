import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import create_async_engine

from studypilot.api.app import create_app
from studypilot.core.errors import AttemptRequired


class Body(BaseModel):
    title: str


@pytest.fixture
def client() -> TestClient:
    app: FastAPI = create_app()

    @app.post("/api/attempts/{attempt_id}/hints/{level}")
    async def hint(attempt_id: str, level: int) -> None:  # pyright: ignore[reportUnusedFunction]
        raise AttemptRequired('Submit an answer or tap "I\'m stuck" before requesting a hint.')

    @app.post("/api/echo")
    async def echo(body: Body) -> Body:  # pyright: ignore[reportUnusedFunction]
        return body

    @app.get("/api/boom")
    async def boom() -> None:  # pyright: ignore[reportUnusedFunction]
        raise RuntimeError("database password=hunter2 leaked")

    return TestClient(app, raise_server_exceptions=False)


def test_app_error_matches_the_api_md_example(client: TestClient) -> None:
    r = client.post("/api/attempts/0193abc/hints/1")
    assert r.status_code == 409
    assert r.headers["content-type"] == "application/problem+json"
    assert r.json() == {
        "type": "/problems/attempt_required",
        "title": "Attempt required",
        "status": 409,
        "detail": 'Submit an answer or tap "I\'m stuck" before requesting a hint.',
        "code": "attempt_required",
        "instance": "/api/attempts/0193abc/hints/1",
        "errors": [],
    }


def test_validation_error_lists_fields(client: TestClient) -> None:
    r = client.post("/api/echo", json={})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation_error"
    assert body["errors"] == [{"field": "title", "message": "Field required"}]


def test_unknown_route_is_problem_not_found(client: TestClient) -> None:
    r = client.get("/api/nope")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_unhandled_error_is_generic_500_with_request_id(client: TestClient) -> None:
    r = client.get("/api/boom")
    assert r.status_code == 500
    assert r.json()["code"] == "internal_error"
    assert "hunter2" not in r.text
    assert len(r.headers["x-request-id"]) == 32


def test_security_headers_on_api_responses(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_ready_is_503_when_the_database_is_unreachable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreachable = create_async_engine("postgresql+asyncpg://sp:sp@127.0.0.1:1/unused")
    monkeypatch.setattr("studypilot.api.app.get_engine", lambda: unreachable)
    r = client.get("/api/ready")
    assert r.status_code == 503
    assert r.json() == {"status": "database_unavailable"}

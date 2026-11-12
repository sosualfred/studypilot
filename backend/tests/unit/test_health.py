from fastapi.testclient import TestClient

from studypilot.api.app import create_app


def test_health_returns_200() -> None:
    response = TestClient(create_app()).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

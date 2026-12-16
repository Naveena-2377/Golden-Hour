from fastapi.testclient import TestClient
from api.main import app


def test_health():
    assert TestClient(app).get("/v1/health").json()["status"] == "ok"

from fastapi.testclient import TestClient

from app.main import app


# Health endpoint responds without needing a database (lifespan is not started).
def test_health() -> None:
    res = TestClient(app).get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

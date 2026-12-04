import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DASHBOARD_ADMIN_PASSWORD", "test-password")
os.environ.setdefault("DASHBOARD_SESSION_SECRET", "test-secret-value")
os.environ.setdefault("USE_MOCK_EXCHANGE", "true")
os.environ.setdefault("APP_ENV", "test")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("USE_MOCK_EXCHANGE", "true")
    monkeypatch.setenv("DASHBOARD_ADMIN_PASSWORD", "test-password")
    monkeypatch.setenv("DASHBOARD_SESSION_SECRET", "test-secret-value")
    monkeypatch.setenv("COINBASE_PORTFOLIO_UUID", "")
    from app.config import get_settings
    from app.database import reset_engine

    get_settings.cache_clear()
    reset_engine()
    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    reset_engine()
    get_settings.cache_clear()


@pytest.fixture()
def auth(client):
    response = client.post("/api/auth/login", json={"password": "test-password"})
    assert response.status_code == 200, response.text
    token = response.json()["token"]
    return {"Authorization": f"Bearer {token}"}

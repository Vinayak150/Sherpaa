"""HTTP contract tests — no Oracle required."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    from codesherpa.config import clear_settings_cache

    # Override any .env Oracle settings so these tests stay DB-free.
    monkeypatch.setenv("ORACLE_USER", "")
    monkeypatch.setenv("ORACLE_PASSWORD", "")
    monkeypatch.setenv("ORACLE_DSN", "")
    clear_settings_cache()
    from codesherpa.main import app

    return TestClient(app)


def test_health_ok(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data.get("status") == "ok"
    assert "oracle_configured" in data
    assert r.headers.get("X-Request-ID")


def test_ready_without_oracle(client: TestClient) -> None:
    r = client.get("/api/ready")
    assert r.status_code == 503
    body = r.json()
    assert body.get("ready") is False


def test_chat_validation_error(client: TestClient) -> None:
    r = client.post("/api/chat", json={"project_id": 1, "message": ""})
    assert r.status_code == 422
    err = r.json().get("error", {})
    assert err.get("code") == "validation_error"


def test_projects_requires_oracle(client: TestClient) -> None:
    r = client.get("/api/projects")
    assert r.status_code == 503
    err = r.json().get("error", {})
    assert "oracle" in (err.get("message") or "").lower()

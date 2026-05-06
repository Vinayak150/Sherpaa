"""Integration-style API checks (TestClient, no Oracle)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from codesherpa.config import clear_settings_cache

    monkeypatch.setenv("ORACLE_USER", "")
    monkeypatch.setenv("ORACLE_PASSWORD", "")
    monkeypatch.setenv("ORACLE_DSN", "")
    clear_settings_cache()
    from codesherpa.main import app

    return TestClient(app)


@pytest.mark.integration
def test_health_returns_request_id_header(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.headers.get("X-Request-ID")


@pytest.mark.integration
def test_error_body_includes_request_id(client: TestClient) -> None:
    r = client.get("/api/projects")
    assert r.status_code == 503
    body = r.json()
    assert "error" in body
    assert body["error"].get("request_id")
    assert r.headers.get("X-Request-ID") == body["error"].get("request_id")

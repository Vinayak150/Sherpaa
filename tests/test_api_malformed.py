"""Malformed bodies and paths — no Oracle required."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    from codesherpa.config import clear_settings_cache

    monkeypatch.setenv("ORACLE_USER", "")
    monkeypatch.setenv("ORACLE_PASSWORD", "")
    monkeypatch.setenv("ORACLE_DSN", "")
    clear_settings_cache()
    from codesherpa.main import app

    return TestClient(app)


def test_chat_not_json_body(client: TestClient) -> None:
    r = client.post("/api/chat", content=b"not json{{{", headers={"Content-Type": "application/json"})
    assert r.status_code == 422


def test_chat_wrong_types(client: TestClient) -> None:
    r = client.post(
        "/api/chat",
        json={"project_id": "x", "message": "hi", "conversation_history": [], "follow_up_mode": True},
    )
    assert r.status_code == 422


def test_memory_search_not_json(client: TestClient) -> None:
    r = client.post("/api/memory/search", content=b"[", headers={"Content-Type": "application/json"})
    assert r.status_code == 422


def test_semantic_post_wrong_shape(client: TestClient) -> None:
    r = client.post("/api/projects/1/memory/semantic", json={"wrong": True})
    assert r.status_code == 422


def test_ingest_resume_bad_type(client: TestClient) -> None:
    r = client.post("/api/projects/1/ingest", json={"resume_job_id": "foo"})
    assert r.status_code == 422


def test_project_create_invalid_body(client: TestClient) -> None:
    r = client.post("/api/projects", json={})
    assert r.status_code == 422


def test_project_create_non_string_source(client: TestClient) -> None:
    r = client.post(
        "/api/projects",
        json={"name": "n", "source_path": 123},
    )
    assert r.status_code == 422

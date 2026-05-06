import os

import pytest


@pytest.fixture(autouse=True)
def clear_settings(monkeypatch):
    from codesherpa.config import clear_settings_cache

    clear_settings_cache()
    yield
    clear_settings_cache()


def test_settings_from_env(monkeypatch):
    from codesherpa.config import Settings, clear_settings_cache

    clear_settings_cache()
    monkeypatch.setenv("ORACLE_USER", "u")
    monkeypatch.setenv("ORACLE_PASSWORD", "p")
    monkeypatch.setenv("ORACLE_DSN", "localhost/xe")
    s = Settings()
    assert s.oracle_configured()
    assert s.cors_origin_list()


def test_llm_local_mode(monkeypatch):
    from codesherpa.config import Settings

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("LOCAL_MODE", "true")
    s = Settings()
    assert not s.llm_configured()

from codesherpa.agent.classification import classify_intent
from codesherpa.config import clear_settings_cache
from codesherpa.models.schemas import QueryIntent


def test_classification_no_llm(monkeypatch):
    clear_settings_cache()
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("LOCAL_MODE", "true")
    intent, meta = classify_intent("What is foo?", [])
    assert intent == QueryIntent.specific_question
    assert meta.get("rationale")
    clear_settings_cache()

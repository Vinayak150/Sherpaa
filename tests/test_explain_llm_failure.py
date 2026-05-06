"""explain_with_evidence degrades when the LLM call fails."""

from __future__ import annotations

from unittest.mock import MagicMock, patch


def test_explain_with_evidence_shows_evidence_when_llm_fails() -> None:
    from codesherpa.agent import explanation as exp

    s = MagicMock()
    s.llm_configured.return_value = True
    s.llm_model = "gpt-4o-mini"
    s.llm_temperature = 0.2
    s.openai_api_key = "sk-test"
    s.openai_api_base = None

    mock_llm = MagicMock()
    mock_llm.invoke.side_effect = RuntimeError("connection refused")

    with patch.object(exp, "ChatOpenAI", return_value=mock_llm):
        out = exp.explain_with_evidence("why?", "EVIDENCE_BODY_MARKER_X", s)

    assert "EVIDENCE_BODY_MARKER_X" in out
    assert "could not complete" in out.lower()

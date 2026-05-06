"""Agent path degrades without leaking exception details when configured."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from codesherpa.models.schemas import QueryIntent


def test_agent_invoke_failure_hides_detail_when_not_exposing() -> None:
    from codesherpa.agent import runner

    s = MagicMock()
    s.llm_configured.return_value = True
    s.llm_model = "gpt-4o-mini"
    s.llm_temperature = 0.1
    s.openai_api_key = "sk-test"
    s.openai_api_base = None
    s.agent_max_iterations = 4
    s.agent_max_tool_calls = 8
    s.app_expose_error_detail = False

    mock_agent = MagicMock()
    mock_agent.invoke.side_effect = RuntimeError("secret_provider_token_xyz")

    with patch.object(runner.repo, "get_project", return_value={"source_path": None}):
        with patch.object(runner, "classify_intent", return_value=(QueryIntent.specific_question, {})):
            with patch.object(runner, "ChatOpenAI"):
                with patch.object(runner, "create_react_agent", return_value=mock_agent):
                    out = runner.run_chat_turn(
                        1,
                        "find foo",
                        [],
                        follow_up_mode=False,
                        settings=s,
                    )

    assert "secret_provider_token_xyz" not in out.answer
    assert "narrower" in out.answer.lower() or "logs" in out.answer.lower()


def test_agent_invoke_failure_shows_detail_when_exposing() -> None:
    from codesherpa.agent import runner

    s = MagicMock()
    s.llm_configured.return_value = True
    s.llm_model = "gpt-4o-mini"
    s.llm_temperature = 0.1
    s.openai_api_key = "sk-test"
    s.openai_api_base = None
    s.agent_max_iterations = 4
    s.agent_max_tool_calls = 8
    s.app_expose_error_detail = True

    mock_agent = MagicMock()
    mock_agent.invoke.side_effect = RuntimeError("visible_err")

    with patch.object(runner.repo, "get_project", return_value={"source_path": None}):
        with patch.object(runner, "classify_intent", return_value=(QueryIntent.specific_question, {})):
            with patch.object(runner, "ChatOpenAI"):
                with patch.object(runner, "create_react_agent", return_value=mock_agent):
                    out = runner.run_chat_turn(
                        1,
                        "find foo",
                        [],
                        follow_up_mode=False,
                        settings=s,
                    )

    assert "visible_err" in out.answer

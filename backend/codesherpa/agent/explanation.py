"""Grounded explanation chain (LangChain) — optional final polish."""

from __future__ import annotations

import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from codesherpa.agent.prompts import explain_prompt_v1
from codesherpa.config import Settings, get_settings

logger = logging.getLogger(__name__)


def explain_with_evidence(question: str, evidence: str, settings: Settings | None = None) -> str:
    s = settings or get_settings()
    if not s.llm_configured():
        return (
            "LLM is not configured (set OPENAI_API_KEY or disable LOCAL_MODE). Evidence summary:\n\n"
            + evidence[:8000]
        )
    llm = ChatOpenAI(
        model=s.llm_model,
        temperature=s.llm_temperature,
        api_key=s.openai_api_key,
        base_url=s.openai_api_base or None,
    )
    prompt = explain_prompt_v1(question, evidence)
    try:
        resp = llm.invoke(
            [
                SystemMessage(
                    content="You are a precise senior engineer. Follow the user template exactly."
                ),
                HumanMessage(content=prompt),
            ]
        )
    except Exception as e:  # noqa: BLE001 — auth, rate limits, network
        logger.warning("explain_with_evidence LLM invoke failed: %s", e)
        return (
            "The configured LLM could not complete this request (network, authentication, or "
            "provider error). Evidence follows:\n\n"
            + evidence[:8000]
        )
    return str(resp.content or "").strip()

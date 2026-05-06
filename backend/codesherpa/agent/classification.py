"""Single-call LLM intent classification — JSON output."""

from __future__ import annotations

import json
import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from codesherpa.agent.prompts import classify_prompt_v1
from codesherpa.config import Settings, get_settings
from codesherpa.models.schemas import QueryIntent

logger = logging.getLogger(__name__)


def classify_intent(
    message: str,
    conversation_history: list[dict[str, str]],
    settings: Settings | None = None,
) -> tuple[QueryIntent, dict]:
    s = settings or get_settings()
    hist_lines = []
    for m in conversation_history[-12:]:
        role = m.get("role", "user")
        content = (m.get("content") or "")[:2000]
        hist_lines.append(f"{role}: {content}")
    history = "\n".join(hist_lines) if hist_lines else "(none)"
    prompt = classify_prompt_v1(history, message)

    if not s.llm_configured():
        return QueryIntent.specific_question, {
            "rationale": "LLM unavailable; defaulting",
            "needs_clarification": False,
            "raw": None,
        }

    llm = ChatOpenAI(
        model=s.llm_model,
        temperature=0,
        api_key=s.openai_api_key,
        base_url=s.openai_api_base or None,
    )
    try:
        resp = llm.invoke(
            [
                SystemMessage(
                    content="You output only valid minified JSON for classification. No prose."
                ),
                HumanMessage(content=prompt),
            ]
        )
        text = (resp.content or "").strip()
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            text = m.group(0)
        data = json.loads(text)
        raw_intent = str(data.get("intent", "unknown")).lower().replace("-", "_")
        try:
            intent = QueryIntent(raw_intent)
        except ValueError:
            intent = QueryIntent.unknown
        return intent, {**data, "raw": text}
    except Exception as e:  # noqa: BLE001
        logger.warning("Classification failed: %s", e)
        return QueryIntent.unknown, {"error": str(e), "needs_clarification": False}

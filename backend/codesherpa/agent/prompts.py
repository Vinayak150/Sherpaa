"""Versioned prompt templates loaded from package files."""

from __future__ import annotations

from pathlib import Path

PROMPT_VERSION = "v1"
_TEMPLATE_DIR = Path(__file__).resolve().parent / "prompt_templates"


def _read(name: str) -> str:
    return (_TEMPLATE_DIR / name).read_text(encoding="utf-8")


def classify_prompt_v1(history: str, message: str) -> str:
    return _read("classify_v1.txt").format(history=history, message=message)


def system_agent_prompt_v1(project_id: int, memory_block: str, follow_up: bool) -> str:
    return _read("system_agent_v1.txt").format(
        project_id=project_id,
        memory_block=memory_block,
        follow_up=str(follow_up),
    )


def explain_prompt_v1(question: str, evidence: str) -> str:
    return _read("explain_v1.txt").format(question=question, evidence=evidence)

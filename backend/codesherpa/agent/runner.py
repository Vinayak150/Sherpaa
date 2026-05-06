"""LangGraph ReAct agent with bounded recursion and progress events."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent

from codesherpa.agent.classification import classify_intent
from codesherpa.agent.explanation import explain_with_evidence
from codesherpa.agent.prompts import system_agent_prompt_v1
from codesherpa.agent.tools import build_tools
from codesherpa.config import Settings, get_settings
from codesherpa.database import repo
from codesherpa.memory.service import MemoryService
from codesherpa.models.schemas import CitationOut, QueryIntent
from codesherpa.retrieval.hybrid import format_context_for_llm, hybrid_search

logger = logging.getLogger(__name__)

ProgressCb = Callable[[dict[str, Any]], None]


@dataclass
class ChatTurnResult:
    answer: str
    intent: str
    citations: list[CitationOut] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    used_agent: bool = False
    retrieval_debug: dict[str, Any] | None = None


def _map_response(project_id: int) -> str:
    stats = repo.map_project_stats(project_id)
    return json.dumps(stats, indent=2)


def run_chat_turn(
    project_id: int,
    message: str,
    conversation_history: list[dict[str, str]],
    follow_up_mode: bool = True,
    settings: Settings | None = None,
    on_progress: ProgressCb | None = None,
    memory_service: MemoryService | None = None,
    debug_retrieval: bool = False,
) -> ChatTurnResult:
    s = settings or get_settings()
    mem = memory_service or MemoryService(s)
    events: list[dict[str, Any]] = []

    def emit(e: dict[str, Any]) -> None:
        events.append(e)
        if on_progress:
            on_progress(e)

    intent, cls_meta = classify_intent(message, conversation_history, s)
    emit({"type": "classified", "intent": intent.value, "meta": cls_meta})

    if cls_meta.get("needs_clarification"):
        q = cls_meta.get("clarifying_question") or "Could you clarify your question?"
        return ChatTurnResult(answer=q, intent=intent.value, events=events)

    mem_block = ""
    if follow_up_mode:
        mem_block = (
            mem.semantic_context_block(project_id) + "\n\n" + mem.episodic_context_block(project_id)
        ).strip()

    proj = repo.get_project(project_id)
    root: Path | None = None
    if proj and proj.get("source_path"):
        try:
            root = Path(str(proj["source_path"])).resolve()
            if not root.is_dir():
                root = None
        except Exception:  # noqa: BLE001
            root = None

    if intent == QueryIntent.map_request:
        emit({"type": "branch", "branch": "map"})
        body = _map_response(project_id)
        if s.llm_configured():
            evidence = "Repository map statistics (JSON):\n" + body
            answer = explain_with_evidence(
                "Summarize this repository map for the developer with clear sections.", evidence, s
            )
        else:
            answer = body
        return ChatTurnResult(
            answer=answer,
            intent=intent.value,
            citations=[],
            events=events,
            used_agent=False,
        )

    if not s.llm_configured():
        rw: list[str] = []
        dbg: dict[str, Any] | None = {} if debug_retrieval else None
        chunks, confident = hybrid_search(project_id, message, s, retrieval_warnings=rw, debug=dbg)
        emit({"type": "retrieval", "chunks": len(chunks), "confident": confident, "warnings": rw})
        if rw:
            emit({"type": "retrieval_warning", "warnings": rw})
        if not chunks:
            msg = (
                "No relevant code was found in the index for this project. "
                "Ingest or re-ingest the repository, or refine your question."
            )
            if rw:
                msg += "\n\nRetrieval notes: " + "; ".join(rw)
            return ChatTurnResult(
                answer=msg,
                intent=intent.value,
                events=events,
                retrieval_debug=dbg if debug_retrieval else None,
            )
        evidence = format_context_for_llm(chunks)
        answer = explain_with_evidence(message, evidence, s)
        if not confident:
            answer = (
                "The following answer may be incomplete or low-confidence; verify in the cited files.\n\n"
                + answer
            )
        if rw:
            answer += "\n\nRetrieval notes: " + "; ".join(rw)
        cits = [
            CitationOut(
                chunk_id=c.chunk_id,
                file_path=c.file_path,
                chunk_type=c.chunk_type,
                language=c.language,
                start_line=c.start_line,
                end_line=c.end_line,
                score=c.merged_score,
            )
            for c in chunks[:15]
        ]
        try:
            files = sorted({c.file_path for c in chunks[:20]})
            mem.record_episode(
                project_id, message, files, [c.chunk_id for c in chunks[:50]], answer[:2000]
            )
        except Exception:  # noqa: BLE001
            logger.exception("episodic write failed project_id=%s", project_id)
        return ChatTurnResult(
            answer=answer,
            intent=intent.value,
            citations=cits,
            events=events,
            used_agent=False,
            retrieval_debug=dbg if debug_retrieval else None,
        )

    llm = ChatOpenAI(
        model=s.llm_model,
        temperature=s.llm_temperature,
        api_key=s.openai_api_key,
        base_url=s.openai_api_base or None,
    )
    tools = build_tools(project_id, root, on_progress=emit)
    sys = system_agent_prompt_v1(project_id, mem_block or "(none)", follow_up_mode)
    agent = create_react_agent(llm, tools, prompt=SystemMessage(content=sys))

    hist_msgs: list[Any] = []
    for m in conversation_history[-20:]:
        role = m.get("role", "user")
        content = m.get("content") or ""
        if role == "assistant":
            hist_msgs.append(AIMessage(content=content))
        else:
            hist_msgs.append(HumanMessage(content=content))
    hist_msgs.append(HumanMessage(content=message))

    tool_budget = max(24, min(256, s.agent_max_tool_calls * 2 + 16))
    emit(
        {
            "type": "agent_start",
            "max_iterations": s.agent_max_iterations,
            "recursion_limit": tool_budget,
        }
    )
    try:
        out = agent.invoke(
            {"messages": hist_msgs},
            config={"recursion_limit": tool_budget},
        )
    except RecursionError as e:
        logger.exception("Agent hit recursion limit")
        emit({"type": "agent_error", "error": "recursion_limit", "detail": str(e)})
        return ChatTurnResult(
            answer=(
                "Stopped: tool / reasoning limit reached. Ask a narrower question or "
                "enable follow-up mode and split the task."
            ),
            intent=intent.value,
            events=events,
            used_agent=True,
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("Agent failed")
        emit({"type": "agent_error", "error": str(e)})
        if s.app_expose_error_detail:
            answer = f"The agent stopped due to an error: {e}"
        else:
            answer = (
                "The agent stopped due to an error. Try a narrower question, verify the LLM "
                "API is reachable, or check server logs for details."
            )
        return ChatTurnResult(
            answer=answer,
            intent=intent.value,
            events=events,
            used_agent=True,
        )

    msgs = out.get("messages", [])
    final_text = ""
    for m in reversed(msgs):
        if isinstance(m, AIMessage) and m.content:
            final_text = str(m.content)
            break
    if not final_text:
        final_text = "No assistant message produced."

    emit({"type": "agent_done", "chars": len(final_text)})

    # Citations from last successful search_code is opaque; run one retrieval pass for UI citations
    rw_cit: list[str] = []
    dbg2: dict[str, Any] | None = {} if debug_retrieval else None
    chunks, _conf = hybrid_search(project_id, message, s, retrieval_warnings=rw_cit, debug=dbg2)
    if rw_cit:
        emit({"type": "retrieval_warning", "warnings": rw_cit})
    cits = [
        CitationOut(
            chunk_id=c.chunk_id,
            file_path=c.file_path,
            chunk_type=c.chunk_type,
            language=c.language,
            start_line=c.start_line,
            end_line=c.end_line,
            score=c.merged_score,
        )
        for c in chunks[:15]
    ]

    try:
        files = sorted({c.file_path for c in chunks[:20]})
        summary = final_text[:2000]
        mem.record_episode(project_id, message, files, [c.chunk_id for c in chunks[:50]], summary)
    except Exception:  # noqa: BLE001
        logger.exception("episodic write failed project_id=%s", project_id)

    if rw_cit:
        final_text += "\n\nRetrieval notes: " + "; ".join(rw_cit)

    return ChatTurnResult(
        answer=final_text,
        intent=intent.value,
        citations=cits,
        events=events,
        used_agent=True,
        retrieval_debug=dbg2 if debug_retrieval else None,
    )

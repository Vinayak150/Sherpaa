"""LangChain tools bound to a project — emit progress callbacks."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Annotated, Any, Callable, Optional

from langchain_core.tools import tool

from codesherpa.database import repo
from codesherpa.parsing.dependencies import extract_dependencies
from codesherpa.retrieval.hybrid import format_context_for_llm, hybrid_search
from codesherpa.utils.request_context import get_request_id

logger = logging.getLogger(__name__)


def _trace_tool(tool: str, project_id: int, duration_ms: float, **fields: Any) -> None:
    rid = get_request_id() or "-"
    tail = " ".join(f"{k}={v}" for k, v in fields.items())
    logger.info(
        "agent_tool_trace tool=%s project_id=%s duration_ms=%.1f request_id=%s %s",
        tool,
        project_id,
        duration_ms,
        rid,
        tail,
    )


ProgressCb = Callable[[dict[str, Any]], None]


def build_tools(
    project_id: int,
    source_root: Path | None,
    on_progress: ProgressCb | None = None,
) -> list:
    def emit(payload: dict[str, Any]) -> None:
        if on_progress:
            on_progress(payload)

    @tool
    def search_code(
        query: str,
        language: Annotated[Optional[str], "Filter by language, e.g. python, javascript"] = None,
        chunk_type: Annotated[
            Optional[str], "Optional chunk type: function, class, module, fallback"
        ] = None,
    ) -> str:
        """Search the indexed codebase with hybrid vector + full-text retrieval. Pass natural language or symbol names."""
        t0 = time.perf_counter()
        emit(
            {
                "type": "tool_start",
                "tool": "search_code",
                "query": query,
                "language": language,
                "chunk_type": chunk_type,
            }
        )
        rw: list[str] = []
        try:
            chunks, confident = hybrid_search(
                project_id,
                query,
                language=language,
                chunk_type=chunk_type,
                retrieval_warnings=rw,
            )
            if not chunks:
                emit({"type": "tool_end", "tool": "search_code", "hits": 0, "warnings": rw})
                msg = "No relevant indexed chunks found for this query."
                if rw:
                    msg += "\n\nRetrieval notes: " + "; ".join(rw)
                return msg
            if not confident:
                emit(
                    {
                        "type": "tool_end",
                        "tool": "search_code",
                        "hits": len(chunks),
                        "low_confidence": True,
                    }
                )
                note = ""
                if rw:
                    note = "\n\nRetrieval notes: " + "; ".join(rw)
                return (
                    "Low-confidence retrieval results; verify manually.\n"
                    + format_context_for_llm(chunks[:8])
                    + note
                )
            ctx = format_context_for_llm(chunks[:12])
            deps: list[str] = []
            for c in chunks[:5]:
                deps.extend(extract_dependencies(c.language or "", c.text))
            uniq = sorted(set(deps))[:40]
            dep_hint = ""
            if uniq:
                dep_hint = "\nSuggested dependency follow-ups: " + ", ".join(uniq[:15])
            emit({"type": "tool_end", "tool": "search_code", "hits": len(chunks), "warnings": rw})
            tail = dep_hint
            if rw:
                tail += "\n\nRetrieval notes: " + "; ".join(rw)
            return ctx + tail
        except Exception as e:  # noqa: BLE001
            logger.exception("search_code failed")
            emit({"type": "tool_error", "tool": "search_code", "error": str(e)})
            return f"search_code failed: {e}"
        finally:
            _trace_tool(
                "search_code", project_id, (time.perf_counter() - t0) * 1000, query=query[:80]
            )

    @tool
    def read_file(file_path: str) -> str:
        """Read full source for a project-relative file path when available on disk or from indexed chunks."""
        t0 = time.perf_counter()
        emit({"type": "tool_start", "tool": "read_file", "file_path": file_path})
        try:
            text: str | None = None
            if source_root:
                p = (source_root / file_path).resolve()
                try:
                    p.relative_to(source_root)
                except ValueError:
                    emit({"type": "tool_error", "tool": "read_file", "error": "path_escape"})
                    return "Invalid path."
                if p.is_file():
                    text = p.read_text(encoding="utf-8", errors="replace")
            if text is None:
                text = repo.read_file_text_for_project(project_id, file_path)
            if text is None:
                emit({"type": "tool_end", "tool": "read_file", "found": False})
                return "File not found on disk or in index."
            emit({"type": "tool_end", "tool": "read_file", "found": True, "chars": len(text)})
            return text[:120000] + ("\n...[truncated]" if len(text) > 120000 else "")
        except Exception as e:  # noqa: BLE001
            logger.exception("read_file failed")
            emit({"type": "tool_error", "tool": "read_file", "error": str(e)})
            return f"read_file failed: {e}"
        finally:
            _trace_tool(
                "read_file",
                project_id,
                (time.perf_counter() - t0) * 1000,
                file_path=file_path[:120],
            )

    @tool
    def list_files(pattern: str = "") -> str:
        """List indexed file paths, optional substring filter."""
        t0 = time.perf_counter()
        emit({"type": "tool_start", "tool": "list_files", "pattern": pattern})
        try:
            paths = repo.list_file_paths(project_id, pattern or None)
            emit({"type": "tool_end", "tool": "list_files", "count": len(paths)})
            return json.dumps(paths[:400])
        except Exception as e:  # noqa: BLE001
            emit({"type": "tool_error", "tool": "list_files", "error": str(e)})
            return f"list_files failed: {e}"
        finally:
            _trace_tool(
                "list_files", project_id, (time.perf_counter() - t0) * 1000, pattern=pattern[:80]
            )

    return [search_code, read_file, list_files]

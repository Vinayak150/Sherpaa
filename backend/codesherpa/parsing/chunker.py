"""Logical chunking: Python AST; other languages via brace/heuristic scanners."""

from __future__ import annotations

import ast
import logging
import re
from codesherpa.models.schemas import ChunkRecord, ChunkType
from codesherpa.parsing.languages import detect_language
from codesherpa.utils.hashing import sha256_text

logger = logging.getLogger(__name__)


def _lines_to_char_offsets(text: str, start_line: int, end_line: int) -> tuple[int, int]:
    lines = text.splitlines(keepends=True)
    if start_line < 1:
        start_line = 1
    if end_line < start_line:
        end_line = start_line
    pos = 0
    start_char = 0
    end_char = len(text)
    cur_line = 1
    for line in lines:
        if cur_line == start_line:
            start_char = pos
        if cur_line == end_line:
            end_char = pos + len(line)
            break
        pos += len(line)
        cur_line += 1
    return start_char, min(end_char, len(text))


def _record(
    file_path: str,
    language: str,
    chunk_type: ChunkType,
    text: str,
    start: int,
    end: int,
    start_line: int | None,
    end_line: int | None,
) -> ChunkRecord:
    snippet = text[start:end]
    return ChunkRecord(
        file_path=file_path,
        language=language,
        chunk_type=chunk_type,
        start_char=start,
        end_char=end,
        start_line=start_line,
        end_line=end_line,
        text=snippet,
        content_hash=sha256_text(f"{file_path}|{start}|{end}|{snippet}"),
    )


def chunk_python(file_path: str, text: str) -> list[ChunkRecord]:
    language = "python"
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        logger.warning("Python parse failed %s: %s", file_path, e)
        return _fallback_file_chunk(file_path, language, text)

    out: list[ChunkRecord] = []

    class V(ast.NodeVisitor):
        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
            self._add(node, ChunkType.function)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
            self._add(node, ChunkType.function)

        def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802
            self._add(node, ChunkType.class_)

        def _add(self, node: ast.AST, ct: ChunkType) -> None:
            start_line = getattr(node, "lineno", None)
            end_line = getattr(node, "end_lineno", None)
            if start_line is None:
                return
            if end_line is None:
                end_line = start_line
            sc, ec = _lines_to_char_offsets(text, start_line, end_line)
            out.append(_record(file_path, language, ct, text, sc, ec, start_line, end_line))

    V().visit(tree)

    if not out:
        return _fallback_module_chunk(file_path, language, text)
    return out


def _fallback_module_chunk(file_path: str, language: str, text: str) -> list[ChunkRecord]:
    return [
        _record(
            file_path, language, ChunkType.module, text, 0, len(text), 1, len(text.splitlines())
        )
    ]


def _fallback_file_chunk(file_path: str, language: str, text: str) -> list[ChunkRecord]:
    return _fallback_module_chunk(file_path, language, text)


def _chunk_brace_language(file_path: str, language: str, text: str) -> list[ChunkRecord]:
    """Heuristic: function-like blocks for C-style braces (go, java, js, ts)."""
    out: list[ChunkRecord] = []
    n = len(text)
    pattern = re.compile(
        r"(?:^|\n)\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(|"
        r"(?:^|\n)\s*(?:export\s+)?(?:async\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?\(|"
        r"(?:^|\n)\s*(?:export\s+)?class\s+(\w+)\b|"
        r"(?:^|\n)\s*func\s+(\w+)\s*\(|"
        r"(?:^|\n)\s*(?:public|private|protected|static|\s)*[\w<>,\s]+\s+(\w+)\s*\([^)]*\)\s*(?:throws\s+[\w.,\s]+)?\s*\{"
    )

    for m in pattern.finditer(text):
        block_start = m.end() - 1
        if block_start < 0 or block_start >= n or text[block_start] != "{":
            brace_pos = text.find("{", m.start(), min(m.end() + 200, n))
            if brace_pos < 0:
                continue
            block_start = brace_pos
        depth = 0
        j = block_start
        start_line = text.count("\n", 0, m.start()) + 1
        while j < n:
            c = text[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    end_line = text.count("\n", 0, j) + 1
                    ct = ChunkType.class_ if "class" in m.group(0) else ChunkType.function
                    out.append(
                        _record(
                            file_path,
                            language,
                            ct,
                            text,
                            m.start(),
                            j + 1,
                            start_line,
                            end_line,
                        )
                    )
                    break
            j += 1

    if not out:
        return _fallback_module_chunk(file_path, language, text)
    return out


def _chunk_markdown(file_path: str, text: str) -> list[ChunkRecord]:
    language = "markdown"
    parts: list[ChunkRecord] = []
    headers = list(re.finditer(r"^(#{1,6})\s+(.+)$", text, re.MULTILINE))
    if not headers:
        return _fallback_module_chunk(file_path, language, text)
    for idx, hm in enumerate(headers):
        start = hm.start()
        end = headers[idx + 1].start() if idx + 1 < len(headers) else len(text)
        start_line = text.count("\n", 0, start) + 1
        end_line = text.count("\n", 0, end) + 1
        parts.append(
            _record(file_path, language, ChunkType.module, text, start, end, start_line, end_line)
        )
    return parts


def chunk_source_file(file_path: str, text: str) -> list[ChunkRecord]:
    language = detect_language(file_path)
    if language == "python":
        return chunk_python(file_path, text)
    if language == "markdown":
        return _chunk_markdown(file_path, text)
    if language in ("javascript", "typescript", "go", "java"):
        try:
            return _chunk_brace_language(file_path, language, text)
        except Exception as e:  # noqa: BLE001
            logger.warning("Brace chunk failed %s: %s", file_path, e)
            return _fallback_file_chunk(file_path, language, text)
    if language in ("text", "unknown"):
        return _fallback_module_chunk(file_path, language or "text", text)
    return _chunk_brace_language(file_path, language, text)

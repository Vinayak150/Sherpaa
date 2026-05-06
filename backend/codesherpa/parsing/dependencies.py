"""Language-aware dependency / reference extraction (best-effort, regex + patterns)."""

from __future__ import annotations

import re
from typing import Iterable


def extract_dependencies(language: str, text: str) -> list[str]:
    lang = (language or "unknown").lower()
    if lang == "python":
        return sorted(set(_python_imports(text)))
    if lang in ("javascript", "typescript"):
        return sorted(set(_js_ts_imports(text)))
    if lang == "go":
        return sorted(set(_go_imports(text)))
    if lang == "java":
        return sorted(set(_java_imports(text)))
    return sorted(set(_generic_paths(text)))


def _python_imports(text: str) -> Iterable[str]:
    for m in re.finditer(
        r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.,\s]+))\s*",
        text,
        re.MULTILINE,
    ):
        mod = m.group(1) or m.group(2) or ""
        mod = mod.split("#")[0].strip()
        if not mod:
            continue
        if mod.startswith("import "):
            mod = mod[7:]
        for part in re.split(r"\s*,\s*", mod):
            part = part.strip().split()[0] if part else ""
            if part and not part.startswith("."):
                yield part.split(".")[0]


def _js_ts_imports(text: str) -> Iterable[str]:
    for m in re.finditer(
        r"""import\s+(?:[\w*{}\s,]+\s+from\s+)?['"]([^'"]+)['"]""",
        text,
    ):
        yield m.group(1)
    for m in re.finditer(r"""require\s*\(\s*['"]([^'"]+)['"]\s*\)""", text):
        yield m.group(1)
    for m in re.finditer(r"""import\s*\(\s*['"]([^'"]+)['"]\s*\)""", text):
        yield m.group(1)


def _go_imports(text: str) -> Iterable[str]:
    block = re.search(r"import\s*\((.*?)\)", text, re.DOTALL)
    if block:
        for m in re.finditer(r'"([^"]+)"', block.group(1)):
            yield m.group(1)
    for m in re.finditer(r'import\s+"([^"]+)"', text):
        yield m.group(1)


def _java_imports(text: str) -> Iterable[str]:
    for m in re.finditer(r"^\s*import\s+(?:static\s+)?([\w.]+)\s*;", text, re.MULTILINE):
        yield m.group(1)
    for m in re.finditer(
        r"\b(?:extends|implements)\s+([\w.]+)\b",
        text,
    ):
        yield m.group(1)


def _generic_paths(text: str) -> Iterable[str]:
    for m in re.finditer(r"""['"]([\w./@-]+/[\w./@-]+)['"]""", text):
        yield m.group(1)

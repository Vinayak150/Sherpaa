"""Language detection and binary heuristics."""

from __future__ import annotations

from pathlib import Path

_EXT_LANG: dict[str, str] = {
    ".py": "python",
    ".pyw": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".go": "go",
    ".java": "java",
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".rst": "text",
    ".json": "text",
    ".yaml": "text",
    ".yml": "text",
    ".toml": "text",
    ".xml": "text",
    ".html": "text",
    ".css": "text",
    ".sh": "text",
    ".sql": "text",
}


def detect_language(path: str | Path) -> str:
    ext = Path(path).suffix.lower()
    return _EXT_LANG.get(ext, "unknown")


def is_probably_binary(data: bytes) -> bool:
    if b"\x00" in data[:8192]:
        return True
    if not data:
        return False
    textish = sum(1 for b in data[:4096] if 32 <= b < 127 or b in (9, 10, 13))
    return textish / min(len(data), 4096) < 0.7


DEFAULT_IGNORE_DIR_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        ".tox",
        ".nox",
        "dist",
        "build",
        "target",
        ".gradle",
        ".idea",
        ".vscode",
        "coverage",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "vendor",
        "bower_components",
        ".next",
        ".nuxt",
        "out",
        "generated",
        "gen",
    }
)


ALLOWED_DOT_DIRS = frozenset({".github"})


def should_skip_dir(name: str, extra_ignore: frozenset[str] | None = None) -> bool:
    ignore = DEFAULT_IGNORE_DIR_NAMES
    if extra_ignore:
        ignore = ignore | extra_ignore
    if name in ignore:
        return True
    if name.startswith(".") and name not in ALLOWED_DOT_DIRS:
        return True
    return False

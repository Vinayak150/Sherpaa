"""Oracle Text CONTAINS and LIKE pattern safety."""

from __future__ import annotations

import re


def escape_like_pattern(substring: str) -> str:
    """Escape %, _, and \\ for use in LIKE ... ESCAPE '\\'."""
    s = substring.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return s


def build_contains_boolean_query(raw: str, max_tokens: int = 12) -> str | None:
    """
    Build a conservative Oracle Text boolean query (AND of tokens).
    Returns None if there is nothing safe to pass to CONTAINS — caller should use LIKE.
    """
    if not raw or not raw.strip():
        return None
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_.]{0,127}", raw)
    if not tokens:
        return None
    parts: list[str] = []
    seen: set[str] = set()
    for t in tokens[:max_tokens]:
        key = t.lower()
        if key in seen:
            continue
        seen.add(key)
        parts.append(t)
    if not parts:
        return None
    return " AND ".join(parts)

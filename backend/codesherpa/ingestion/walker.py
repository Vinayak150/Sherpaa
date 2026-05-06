"""Filesystem walk with ignore rules, symlink and size guards."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

from codesherpa.config import Settings, get_settings
from codesherpa.parsing.languages import is_probably_binary, should_skip_dir


def iter_source_files(
    root: str | Path,
    settings: Settings | None = None,
) -> Iterator[Path]:
    s = settings or get_settings()
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        return
    max_bytes = s.ingestion_max_file_bytes
    for dirpath, dirnames, filenames in os.walk(
        root_path, topdown=True, followlinks=False, onerror=None
    ):
        dirnames[:] = [d for d in dirnames if not should_skip_dir(d)]
        base = Path(dirpath)
        for name in filenames:
            p = base / name
            try:
                if p.is_symlink():
                    continue
                st = p.stat()
                if not p.is_file() or st.st_size > max_bytes:
                    continue
            except OSError:
                continue
            yield p


def read_file_safe(path: Path) -> tuple[str | None, str | None]:
    """Return (text, error). Skips binary."""
    try:
        raw = path.read_bytes()
    except OSError as e:
        return None, str(e)
    if is_probably_binary(raw):
        return None, "binary_or_non_text"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        try:
            return raw.decode("utf-8", errors="replace"), None
        except Exception as e:  # noqa: BLE001
            return None, str(e)

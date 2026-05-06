"""Project lifecycle: create, resolve roots, optional Git clone."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from codesherpa.config import Settings, get_settings
from codesherpa.database import repo

logger = logging.getLogger(__name__)


class ProjectService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def clone_dir(self, project_id: int) -> Path:
        base = Path(self._settings.data_dir).resolve() / "repos" / str(project_id)
        base.mkdir(parents=True, exist_ok=True)
        return base

    def create_project(self, name: str, source_path: str | None, github_url: str | None) -> int:
        sp = source_path.strip() if source_path else None
        gh = github_url.strip() if github_url else None
        if gh:
            pid = repo.insert_project(name.strip(), None, gh)
            dest = self.clone_dir(pid)
            if dest.exists() and any(dest.iterdir()):
                shutil.rmtree(dest)
            dest.mkdir(parents=True, exist_ok=True)
            try:
                subprocess.run(
                    ["git", "clone", "--depth", "1", gh, str(dest)],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=600,
                )
            except (
                subprocess.CalledProcessError,
                subprocess.TimeoutExpired,
                FileNotFoundError,
            ) as e:
                logger.error("git clone failed: %s", e)
                raise RuntimeError(f"Git clone failed: {e}") from e
            repo.update_project_source_path(pid, str(dest))
            return pid
        if sp:
            p = Path(sp).expanduser().resolve()
            if not p.is_dir():
                raise FileNotFoundError(f"source_path is not a directory: {p}")
            return repo.insert_project(name.strip(), str(p), None)
        raise ValueError("Either source_path or github_url is required")

    def resolve_root(self, project_id: int) -> Path:
        row = repo.get_project(project_id)
        if not row or not row.get("source_path"):
            raise FileNotFoundError("Project has no resolved source_path")
        root = Path(str(row["source_path"])).resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Project root missing on disk: {root}")
        return root

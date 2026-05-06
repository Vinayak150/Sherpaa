"""Create a dev project pointing at fixtures/sample_repo when Oracle is available."""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SAMPLE = _REPO_ROOT / "fixtures" / "sample_repo"


def main() -> int:
    from codesherpa.config import Settings
    from codesherpa.database import repo
    from codesherpa.projects.service import ProjectService

    s = Settings()
    if not s.oracle_configured():
        print("SKIP: Oracle not configured — seed not run.")
        return 0

    if not _SAMPLE.is_dir():
        print(f"ERROR: sample repo missing at {_SAMPLE}")
        return 1

    root = str(_SAMPLE.resolve())
    name = "sample_repo_fixture"
    rows = repo.list_projects()
    for p in rows:
        if p.name == name:
            print(f"OK: project already exists id={p.id} name={name}")
            return 0

    svc = ProjectService(s)
    pid = svc.create_project(name, root, None)
    print(f"OK: created project id={pid} source_path={root}")
    print("Next: POST /api/projects/{pid}/ingest to index (or use the UI).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

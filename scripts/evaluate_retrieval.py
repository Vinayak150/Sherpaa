#!/usr/bin/env python3
"""
Retrieval evaluation harness: benchmark queries + optional live Oracle hybrid search.

Usage:
  # Deterministic RRF / fixture summary (no database):
  python scripts/evaluate_retrieval.py --mock-only

  # Against a populated project (requires ORACLE_* and embeddings):
  python scripts/evaluate_retrieval.py --project-id 1

Paths are relative to the repository root.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FIXTURES = ROOT / "fixtures"
SAMPLE_REPO = FIXTURES / "sample_repo"
QUERIES_FILE = FIXTURES / "benchmark_queries.json"


def _load_queries() -> dict[str, list[str]]:
    raw = json.loads(QUERIES_FILE.read_text(encoding="utf-8"))
    return {k: list(v) for k, v in raw.items()}


def _print_fixture_summary() -> None:
    print("=== Sample fixture repo (files) ===")
    if not SAMPLE_REPO.is_dir():
        print("  (missing fixtures/sample_repo)")
        return
    for p in sorted(SAMPLE_REPO.rglob("*")):
        if p.is_file():
            rel = p.relative_to(SAMPLE_REPO)
            print(f"  {rel}")


def run_mock_only() -> None:
    sys.path.insert(0, str(BACKEND))
    from codesherpa.retrieval.hybrid import _rrf_merge

    queries = _load_queries()
    print("=== Mock RRF scores (illustrative ranks, no DB) ===")
    for category, qlist in queries.items():
        for q in qlist:
            vec = [(101, 0.92), (202, 0.88)]
            text = [(202, 5.0), (303, 2.0)]
            merged = _rrf_merge(vec, text, k=60)
            top = max(merged, key=lambda i: merged[i])
            print(f"  [{category}] {q[:56]!r} -> top_chunk_id={top} score={merged[top]:.4f}")

    print("=== Exact-identifier boost (same ids, +3.0 to exact leg) ===")
    base = _rrf_merge([(1, 0.9)], [(2, 1.0)], k=60)
    boosted = dict(base)
    boosted[2] = boosted.get(2, 0.0) + 3.0
    print(f"  without_boost order: {sorted(base, key=lambda i: base[i], reverse=True)}")
    print(f"  with_boost order:    {sorted(boosted, key=lambda i: boosted[i], reverse=True)}")


def run_live(project_id: int) -> int:
    sys.path.insert(0, str(BACKEND))
    from codesherpa.config import Settings
    from codesherpa.retrieval.hybrid import hybrid_search

    s = Settings()
    if not s.oracle_configured():
        print("ERROR: Oracle not configured; use --mock-only or set ORACLE_USER/PASSWORD/DSN")
        return 1

    queries = _load_queries()
    print(f"=== Live hybrid search project_id={project_id} ===")
    for category, qlist in queries.items():
        for q in qlist:
            dbg: dict = {}
            chunks, confident = hybrid_search(project_id, q, settings=s, debug=dbg)
            top_paths = [c.file_path for c in chunks[:5]]
            print(
                f"  [{category}] {q[:48]!r} -> hits={len(chunks)} confident={confident} top={top_paths}"
            )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Code Sherpa retrieval evaluation")
    ap.add_argument("--mock-only", action="store_true", help="No Oracle; print fixture + RRF demo")
    ap.add_argument("--project-id", type=int, default=None, help="Run hybrid_search against DB")
    args = ap.parse_args()

    _print_fixture_summary()
    print()

    if args.mock_only or args.project_id is None:
        run_mock_only()
        if args.project_id is None and not args.mock_only:
            print("\n(No --project-id; mock summary only. Use --mock-only to silence this note.)")
        return 0

    return run_live(args.project_id)


if __name__ == "__main__":
    raise SystemExit(main())

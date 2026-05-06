#!/usr/bin/env python3
"""Sample hybrid retrieval evaluation against a populated project (requires Oracle).

Usage (from repo root, with backend venv active):

  cd backend && pip install -e .
  ORACLE_USER=... ORACLE_PASSWORD=... ORACLE_DSN=... \\
    python scripts/eval_retrieval.py --project-id 1 --queries "auth middleware" "UserService"

Exit 0 prints ranked file paths; skips gracefully if Oracle is not configured.
"""

from __future__ import annotations

import argparse
import os
import sys

# Allow running as `python scripts/eval_retrieval.py` from backend/
_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)


def main() -> None:
    parser = argparse.ArgumentParser(description="Hybrid retrieval smoke / eval")
    parser.add_argument("--project-id", type=int, required=True)
    parser.add_argument(
        "--queries",
        nargs="*",
        default=["main entrypoint", "database connection", "error handling"],
    )
    args = parser.parse_args()

    from codesherpa.config import Settings

    s = Settings()
    if not s.oracle_configured():
        print("Oracle not configured (ORACLE_USER/PASSWORD/DSN); skipping eval.")
        sys.exit(0)

    from codesherpa.retrieval.hybrid import hybrid_search

    for q in args.queries:
        dbg: dict = {}
        chunks, confident = hybrid_search(args.project_id, q, settings=s, debug=dbg)
        print(f"\n=== Query: {q!r} ===")
        print(f"confident={confident} chunks={len(chunks)}")
        for c in chunks[:8]:
            print(
                f"  {c.merged_score:.4f}  {c.file_path} "
                f"L{c.start_line}-{c.end_line} v={c.vector_score} t={c.text_score}"
            )
        if dbg.get("ranks"):
            print("  debug ranks (sample):", dbg["ranks"][:5])


if __name__ == "__main__":
    main()

#!/usr/bin/env bash
# Print commands to run API + UI locally (Oracle optional via .env).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cat <<EOF
Code Sherpa — local run (two terminals)

Terminal 1 — API:
  cd $ROOT/backend && source .venv/bin/activate && uvicorn codesherpa.main:app --reload --host 0.0.0.0 --port 8000

Terminal 2 — UI:
  cd $ROOT/frontend && npm run dev

Health: http://127.0.0.1:8000/api/health
Without Oracle, only /api/health and /api/ready (503) work for DB routes.

Docker production-style:
  cd $ROOT && docker compose up --build
EOF

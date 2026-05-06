#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"
# shellcheck disable=SC1091
[[ -f .venv/bin/activate ]] && source .venv/bin/activate
ruff check codesherpa
ruff format --check codesherpa
mypy
cd "$ROOT/frontend"
npm run typecheck
npm run format:check

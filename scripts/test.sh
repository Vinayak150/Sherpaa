#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"
# shellcheck disable=SC1091
[[ -f .venv/bin/activate ]] && source .venv/bin/activate
export ORACLE_USER="${ORACLE_USER:-}"
export ORACLE_PASSWORD="${ORACLE_PASSWORD:-}"
export ORACLE_DSN="${ORACLE_DSN:-}"
cd "$ROOT"
pytest "$@"

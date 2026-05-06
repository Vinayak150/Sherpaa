"""Schema entrypoint — delegates to versioned migrations."""

from __future__ import annotations

import logging
from typing import Any

from codesherpa.config import Settings, get_settings
from codesherpa.database.connection import connection_ctx
from codesherpa.database.exceptions import OracleNotConfiguredError
from codesherpa.database.migrations.runner import MIGRATION_HEAD, run_migrations

logger = logging.getLogger(__name__)

# Back-compat alias
SCHEMA_VERSION = MIGRATION_HEAD


def ensure_schema(settings: Settings | None = None) -> dict[str, Any]:
    """Apply pending migrations; returns combined report."""
    s = settings or get_settings()
    if not s.oracle_configured():
        raise OracleNotConfiguredError(
            "Set ORACLE_USER, ORACLE_PASSWORD, and ORACLE_DSN in environment or .env"
        )
    logger.info(
        "Applying idempotent schema migrations (head=%s, embedding_dim=%s)",
        MIGRATION_HEAD,
        s.embedding_dimension,
    )
    return run_migrations(s)


def ping_database(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    if not s.oracle_configured():
        return False
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM DUAL")
        row = cur.fetchone()
        cur.close()
        return row is not None and row[0] == 1


def readiness_status(settings: Settings | None = None) -> dict[str, Any]:
    """Deep checks for load balancers (Oracle + migration head + optional indexes)."""
    s = settings or get_settings()
    out: dict[str, Any] = {
        "ready": False,
        "oracle_reachable": False,
        "migration_head": MIGRATION_HEAD,
        "schema_version_row": None,
        "indexes_ok": None,
        "index_failures": [],
    }
    if not s.oracle_configured():
        out["reason"] = "oracle_not_configured"
        return out
    try:
        out["oracle_reachable"] = ping_database(s)
    except Exception as e:  # noqa: BLE001
        out["error"] = str(e)
        return out
    if not out["oracle_reachable"]:
        out["reason"] = "oracle_ping_failed"
        return out
    try:
        with connection_ctx() as conn:
            cur = conn.cursor()
            cur.execute("SELECT value FROM cs_schema_meta WHERE key = 'schema_version'")
            row = cur.fetchone()
            out["schema_version_row"] = str(row[0]) if row else None
            cur.execute("SELECT value FROM cs_schema_meta WHERE key = 'index_failures_json'")
            row2 = cur.fetchone()
            if row2 and row2[0]:
                import json

                try:
                    out["index_failures"] = json.loads(str(row2[0]))
                except json.JSONDecodeError:
                    out["index_failures"] = []
            cur.close()
        head_ok = out["schema_version_row"] == MIGRATION_HEAD
        idx_ok = len(out["index_failures"]) == 0
        out["indexes_ok"] = idx_ok
        out["ready"] = head_ok and (idx_ok or not s.oracle_readiness_require_indexes)
        if not out["ready"]:
            out["reason"] = "schema_not_at_head" if not head_ok else "search_indexes_incomplete"
    except Exception as e:  # noqa: BLE001
        out["reason"] = "schema_check_error"
        out["error"] = str(e)
    return out

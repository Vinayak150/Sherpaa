"""Ordered, idempotent migrations — state in cs_schema_meta."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Callable

from codesherpa.config import Settings, get_settings
from codesherpa.database.connection import connection_ctx
from codesherpa.database.ddl import (
    core_table_statements,
    migration_ingestion_job_columns,
    optional_index_statements,
)

logger = logging.getLogger(__name__)

MIGRATION_HEAD = "004"

_META_PREFIX = "migration_"


@dataclass(frozen=True)
class Migration:
    id: str
    description: str
    apply: Callable[[Any, Settings], None]


def _is_applied(cur: Any, mid: str) -> bool:
    try:
        cur.execute(
            "SELECT value FROM cs_schema_meta WHERE key = :k",
            {"k": f"{_META_PREFIX}{mid}"},
        )
        row = cur.fetchone()
        return row is not None and str(row[0]) == "1"
    except Exception:  # noqa: BLE001
        return False


def _mark_applied(cur: Any, conn: Any, mid: str) -> None:
    cur.execute(
        """
        MERGE INTO cs_schema_meta t
        USING (SELECT :k AS key, '1' AS val FROM dual) s
        ON (t.key = s.key)
        WHEN MATCHED THEN UPDATE SET t.value = s.val, t.updated_at = SYSTIMESTAMP
        WHEN NOT MATCHED THEN INSERT (key, value) VALUES (s.key, s.val)
        """,
        {"k": f"{_META_PREFIX}{mid}"},
    )
    conn.commit()


def _apply_core(cur: Any, conn: Any, settings: Settings) -> None:
    for stmt in core_table_statements(settings.embedding_dimension):
        cur.execute(stmt)
    conn.commit()


def _apply_ingestion_cols(cur: Any, conn: Any, _settings: Settings) -> None:
    for stmt in migration_ingestion_job_columns():
        cur.execute(stmt)
    conn.commit()


def _apply_optional_indexes(cur: Any, conn: Any, settings: Settings) -> None:
    failures: list[dict[str, str]] = []
    for name, stmt in optional_index_statements():
        try:
            cur.execute(stmt)
            conn.commit()
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            logger.error("Optional index %s failed: %s", name, msg, exc_info=True)
            failures.append({"name": name, "error": msg})
            if settings.oracle_strict_search_indexes:
                raise
    if failures:
        cur.execute(
            """
            MERGE INTO cs_schema_meta t
            USING (SELECT 'index_failures_json' AS k, :v AS val FROM dual) s
            ON (t.key = s.k)
            WHEN MATCHED THEN UPDATE SET t.value = s.val, t.updated_at = SYSTIMESTAMP
            WHEN NOT MATCHED THEN INSERT (key, value) VALUES (s.k, s.val)
            """,
            [json.dumps(failures)[:4000]],
        )
        conn.commit()


def _migration_steps() -> list[tuple[str, str, Callable[[Any, Any, Settings], None]]]:
    return [
        ("001", "core_tables_and_btree", _apply_core),
        ("002", "ingestion_job_checkpoint_columns", _apply_ingestion_cols),
        ("003", "optional_vector_and_text_indexes", _apply_optional_indexes),
    ]


def run_migrations(settings: Settings | None = None) -> dict[str, Any]:
    """
    Apply pending migrations in order. Each migration runs at most once per database.
    Returns report including indexes_ok and any index_failures when not strict.
    """
    s = settings or get_settings()
    report: dict[str, Any] = {
        "migrations_applied": [],
        "already_applied": [],
        "head": MIGRATION_HEAD,
        "indexes_ok": True,
        "index_failures": [],
    }
    with connection_ctx() as conn:
        cur = conn.cursor()
        for mid, desc, fn in _migration_steps():
            if _is_applied(cur, mid):
                report["already_applied"].append({"id": mid, "description": desc})
                continue
            logger.info("Applying migration %s: %s", mid, desc)
            try:
                fn(cur, conn, s)
                _mark_applied(cur, conn, mid)
                report["migrations_applied"].append({"id": mid, "description": desc})
            except Exception:  # noqa: BLE001
                logger.exception("Migration %s failed", mid)
                cur.close()
                raise
        cur.execute(
            """
            MERGE INTO cs_schema_meta t
            USING (SELECT 'schema_version' AS k, :v AS val FROM dual) s
            ON (t.key = s.k)
            WHEN MATCHED THEN UPDATE SET t.value = s.val, t.updated_at = SYSTIMESTAMP
            WHEN NOT MATCHED THEN INSERT (key, value) VALUES (s.k, s.val)
            """,
            [MIGRATION_HEAD],
        )
        conn.commit()
        cur.execute(
            "SELECT value FROM cs_schema_meta WHERE key = 'index_failures_json'",
        )
        row = cur.fetchone()
        if row and row[0]:
            try:
                report["index_failures"] = json.loads(str(row[0]))
                report["indexes_ok"] = len(report["index_failures"]) == 0
            except json.JSONDecodeError:
                pass
        cur.close()
    return report

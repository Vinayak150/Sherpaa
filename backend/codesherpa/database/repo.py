"""Oracle data access — parameterized SQL, project-scoped."""

from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Sequence

import oracledb

from codesherpa.database.connection import connection_ctx
from codesherpa.database.exceptions import SemanticVectorSearchFailed, VectorSearchFailed
from codesherpa.models.schemas import ProjectOut, RetrievedChunk
from codesherpa.utils.oracle_query import build_contains_boolean_query, escape_like_pattern

logger = logging.getLogger(__name__)


@dataclass
class FileRow:
    id: int
    project_id: int
    file_path: str
    content_hash: str


def update_project_source_path(project_id: int, source_path: str) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE cs_projects SET source_path = :sp WHERE id = :id",
            {"sp": source_path[:4000], "id": project_id},
        )
        conn.commit()
        cur.close()


def map_project_stats(project_id: int) -> dict[str, Any]:
    """Aggregates for map-style queries."""
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT language, COUNT(*) FROM cs_code_chunks
            WHERE project_id = :pid GROUP BY language ORDER BY COUNT(*) DESC
            """,
            {"pid": project_id},
        )
        langs = {str(r[0] or "unknown"): int(r[1]) for r in cur.fetchall()}
        cur.execute(
            """
            SELECT file_path FROM cs_files WHERE project_id = :pid
            ORDER BY file_path FETCH FIRST 2000 ROWS ONLY
            """,
            {"pid": project_id},
        )
        paths = [str(r[0]) for r in cur.fetchall()]
        cur.close()
    entry_hints = [
        p for p in paths if any(x in p.lower() for x in ("main.", "index.", "app.", "__main__"))
    ]
    build_files = [
        p
        for p in paths
        if any(
            p.endswith(s)
            for s in (
                "package.json",
                "pyproject.toml",
                "go.mod",
                "pom.xml",
                "build.gradle",
                "Cargo.toml",
            )
        )
    ]
    container_files = [
        p
        for p in paths
        if any(n in p.lower() for n in ("dockerfile", "docker-compose", ".container"))
    ]
    docs_files = [
        p for p in paths if p.lower().endswith((".md", ".rst", ".txt")) and "readme" in p.lower()
    ]
    top_modules: list[str] = []
    for p in paths:
        parts = p.replace("\\", "/").split("/")
        if parts:
            top_modules.append(parts[0])
    top_level = [f"{k} ({v})" for k, v in Counter(top_modules).most_common(15)]
    return {
        "languages": langs,
        "file_count": len(paths),
        "top_level_dirs": top_level,
        "entry_point_hints": entry_hints[:30],
        "build_files": build_files[:50],
        "container_files": container_files[:30],
        "docs_files": docs_files[:30],
    }


def insert_project(
    name: str,
    source_path: str | None,
    github_url: str | None,
) -> int:
    with connection_ctx() as conn:
        cur = conn.cursor()
        out = cur.var(int)
        cur.execute(
            """
            INSERT INTO cs_projects (name, source_path, github_url)
            VALUES (:name, :sp, :gh)
            RETURNING id INTO :rid
            """,
            {"name": name, "sp": source_path, "gh": github_url, "rid": out},
        )
        conn.commit()
        pid = int(out.getvalue()[0])
        cur.close()
        return pid


def get_project(project_id: int) -> dict[str, Any] | None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, name, source_path, github_url, created_at, last_ingested_at,
                   file_count, chunk_count, ingestion_status, ingestion_lock
            FROM cs_projects WHERE id = :id
            """,
            {"id": project_id},
        )
        desc = [d[0].lower() for d in cur.description]
        row = cur.fetchone()
        cur.close()
        if not row:
            return None
        return dict(zip(desc, row))


def list_projects() -> list[ProjectOut]:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, name, source_path, github_url, created_at, last_ingested_at,
                   file_count, chunk_count, ingestion_status, ingestion_lock
            FROM cs_projects ORDER BY id
            """
        )
        desc = [d[0].lower() for d in cur.description]
        rows = [dict(zip(desc, r)) for r in cur.fetchall()]
        cur.close()
    return [ProjectOut.model_validate(r) for r in rows]


def try_acquire_ingestion_lock(project_id: int, owner: str) -> bool:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE cs_projects
            SET ingestion_lock = 1, ingestion_lock_owner = :own,
                ingestion_status = 'running'
            WHERE id = :id AND ingestion_lock = 0
            """,
            {"id": project_id, "own": owner[:256]},
        )
        n = cur.rowcount
        conn.commit()
        cur.close()
        return n == 1


def release_ingestion_lock(project_id: int, status: str) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE cs_projects
            SET ingestion_lock = 0, ingestion_lock_owner = NULL,
                ingestion_status = :st
            WHERE id = :id
            """,
            {"id": project_id, "st": status[:64]},
        )
        conn.commit()
        cur.close()


def update_project_stats(
    project_id: int,
    file_count: int,
    chunk_count: int,
    last_ingested: datetime | None,
    ingestion_status: str,
) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE cs_projects
            SET file_count = :fc, chunk_count = :cc,
                last_ingested_at = COALESCE(:lia, last_ingested_at),
                ingestion_status = :st
            WHERE id = :id
            """,
            {
                "id": project_id,
                "fc": file_count,
                "cc": chunk_count,
                "lia": last_ingested,
                "st": ingestion_status[:64],
            },
        )
        conn.commit()
        cur.close()


def get_ingestion_job(job_id: int, project_id: int) -> dict[str, Any] | None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, project_id, status, message, files_processed, chunks_created, failures,
                   started_at, completed_at
            FROM cs_ingestion_jobs
            WHERE id = :jid AND project_id = :pid
            """,
            {"jid": job_id, "pid": project_id},
        )
        row = cur.fetchone()
        cur.close()
    if not row:
        return None
    return {
        "id": int(row[0]),
        "project_id": int(row[1]),
        "status": str(row[2] or ""),
        "message": str(row[3]) if row[3] is not None else None,
        "files_processed": int(row[4] or 0),
        "chunks_created": int(row[5] or 0),
        "failures": int(row[6] or 0),
        "started_at": row[7],
        "completed_at": row[8],
    }


def create_ingestion_job(project_id: int) -> int:
    with connection_ctx() as conn:
        cur = conn.cursor()
        rid = cur.var(int)
        cur.execute(
            """
            INSERT INTO cs_ingestion_jobs (project_id, status)
            VALUES (:pid, 'running')
            RETURNING id INTO :rid
            """,
            {"pid": project_id, "rid": rid},
        )
        conn.commit()
        jid = int(rid.getvalue()[0])
        cur.close()
        return jid


def append_ingestion_event(job_id: int, event_type: str, payload: dict[str, Any]) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO cs_ingestion_events (job_id, event_type, payload_json)
            VALUES (:jid, :et, :pj)
            """,
            {"jid": job_id, "et": event_type[:64], "pj": json.dumps(payload)},
        )
        conn.commit()
        cur.close()


def latest_ingestion_job_id(project_id: int) -> int | None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id FROM cs_ingestion_jobs
            WHERE project_id = :pid
            ORDER BY id DESC FETCH FIRST 1 ROWS ONLY
            """,
            {"pid": project_id},
        )
        r = cur.fetchone()
        cur.close()
        return int(r[0]) if r else None


def complete_ingestion_job(
    job_id: int,
    status: str,
    message: str | None,
    files_processed: int,
    chunks_created: int,
    failures: int,
) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE cs_ingestion_jobs
            SET status = :st, message = :msg, files_processed = :fp,
                chunks_created = :cc, failures = :fl, completed_at = SYSTIMESTAMP
            WHERE id = :id
            """,
            {
                "id": job_id,
                "st": status[:64],
                "msg": (message or "")[:4000],
                "fp": files_processed,
                "cc": chunks_created,
                "fl": failures,
            },
        )
        conn.commit()
        cur.close()


def fetch_ingestion_events_after(job_id: int, after_id: int) -> list[dict[str, Any]]:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, event_type, payload_json, created_at
            FROM cs_ingestion_events
            WHERE job_id = :jid AND id > :aid
            ORDER BY id ASC
            """,
            {"jid": job_id, "aid": after_id},
        )
        desc = [d[0].lower() for d in cur.description]
        rows = []
        for r in cur.fetchall():
            d = dict(zip(desc, r))
            if d.get("payload_json"):
                try:
                    d["payload"] = json.loads(d["payload_json"])
                except json.JSONDecodeError:
                    d["payload"] = {}
            rows.append(d)
        cur.close()
    return rows


def get_file_by_path(project_id: int, file_path: str) -> FileRow | None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, project_id, file_path, content_hash
            FROM cs_files WHERE project_id = :pid AND file_path = :fp
            """,
            {"pid": project_id, "fp": file_path[:4000]},
        )
        row = cur.fetchone()
        cur.close()
        if not row:
            return None
        return FileRow(int(row[0]), int(row[1]), str(row[2]), str(row[3]))


def upsert_file_row(
    project_id: int,
    file_path: str,
    language: str | None,
    file_size: int,
    content_hash: str,
) -> int:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id FROM cs_files WHERE project_id = :pid AND file_path = :fp
            """,
            {"pid": project_id, "fp": file_path[:4000]},
        )
        erow = cur.fetchone()
        if erow:
            fid = int(erow[0])
            cur.execute(
                """
                UPDATE cs_files
                SET language = :lang, file_size_bytes = :sz, content_hash = :h,
                    updated_at = SYSTIMESTAMP
                WHERE id = :id
                """,
                {
                    "id": fid,
                    "lang": (language or "")[:64],
                    "sz": file_size,
                    "h": content_hash,
                },
            )
        else:
            rid = cur.var(int)
            cur.execute(
                """
                INSERT INTO cs_files (project_id, file_path, language, file_size_bytes, content_hash)
                VALUES (:pid, :fp, :lang, :sz, :h)
                RETURNING id INTO :rid
                """,
                {
                    "pid": project_id,
                    "fp": file_path[:4000],
                    "lang": (language or "")[:64],
                    "sz": file_size,
                    "h": content_hash,
                    "rid": rid,
                },
            )
            fid = int(rid.getvalue()[0])
        conn.commit()
        cur.close()
        return fid


def delete_chunks_for_file(file_id: int) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM cs_code_chunks WHERE file_id = :fid", {"fid": file_id})
        conn.commit()
        cur.close()


def replace_file_chunks_atomic(
    project_id: int,
    file_id: int,
    rows: Sequence[
        tuple[
            int,
            str,
            str,
            str,
            int,
            int,
            int | None,
            int | None,
            str,
            str,
            list[float],
        ]
    ],
) -> None:
    """Delete existing chunks for file_id then insert new rows in a single transaction."""
    sql = """
        INSERT INTO cs_code_chunks (
          project_id, file_id, file_path, language, chunk_type,
          start_char, end_char, start_line, end_line, chunk_text, content_hash, embedding
        ) VALUES (
          :pid, :fid, :fp, :lang, :ct, :sc, :ec, :sl, :el, :txt, :h, :emb
        )
    """
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM cs_code_chunks WHERE file_id = :fid", {"fid": file_id})
        if rows:
            batch = [
                {
                    "pid": project_id,
                    "fid": r[0],
                    "fp": r[1][:4000],
                    "lang": r[2][:64],
                    "ct": r[3][:32],
                    "sc": r[4],
                    "ec": r[5],
                    "sl": r[6],
                    "el": r[7],
                    "txt": r[8],
                    "h": r[9],
                    "emb": r[10],
                }
                for r in rows
            ]
            cur.setinputsizes(emb=oracledb.DB_TYPE_VECTOR)
            for b in batch:
                cur.execute(sql, b)
        conn.commit()
        cur.close()


def insert_chunks(
    project_id: int,
    rows: Sequence[
        tuple[
            int,
            str,
            str,
            str,
            int,
            int,
            int | None,
            int | None,
            str,
            str,
            list[float],
        ]
    ],
) -> None:
    """rows: file_id, file_path, language, chunk_type, sc, ec, sl, el, text, hash, embedding"""
    if not rows:
        return
    sql = """
        INSERT INTO cs_code_chunks (
          project_id, file_id, file_path, language, chunk_type,
          start_char, end_char, start_line, end_line, chunk_text, content_hash, embedding
        ) VALUES (
          :pid, :fid, :fp, :lang, :ct, :sc, :ec, :sl, :el, :txt, :h, :emb
        )
    """
    with connection_ctx() as conn:
        cur = conn.cursor()
        batch = [
            {
                "pid": project_id,
                "fid": r[0],
                "fp": r[1][:4000],
                "lang": r[2][:64],
                "ct": r[3][:32],
                "sc": r[4],
                "ec": r[5],
                "sl": r[6],
                "el": r[7],
                "txt": r[8],
                "h": r[9],
                "emb": r[10],
            }
            for r in rows
        ]
        cur.setinputsizes(emb=oracledb.DB_TYPE_VECTOR)
        for b in batch:
            cur.execute(sql, b)
        conn.commit()
        cur.close()


def count_project_files_chunks(project_id: int) -> tuple[int, int]:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM cs_files WHERE project_id = :pid", {"pid": project_id})
        fc = int(cur.fetchone()[0])
        cur.execute(
            "SELECT COUNT(*) FROM cs_code_chunks WHERE project_id = :pid", {"pid": project_id}
        )
        cc = int(cur.fetchone()[0])
        cur.close()
    return fc, cc


def read_file_text_for_project(project_id: int, file_path: str) -> str | None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT chunk_text FROM cs_code_chunks
            WHERE project_id = :pid AND file_path = :fp
            ORDER BY start_char
            """,
            {"pid": project_id, "fp": file_path[:4000]},
        )
        parts = [r[0].read() if hasattr(r[0], "read") else str(r[0]) for r in cur.fetchall()]
        cur.close()
    if not parts:
        return None
    return "\n\n".join(parts)


def list_file_paths(project_id: int, pattern: str | None) -> list[str]:
    if pattern and pattern.strip():
        like = f"%{escape_like_pattern(pattern.strip())}%"
    else:
        like = "%"
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT DISTINCT file_path FROM cs_files
            WHERE project_id = :pid AND file_path LIKE :pat ESCAPE '\\'
            ORDER BY file_path FETCH FIRST 500 ROWS ONLY
            """,
            {"pid": project_id, "pat": like[:4000]},
        )
        paths = [str(r[0]) for r in cur.fetchall()]
        cur.close()
    return paths


def vector_search(
    project_id: int,
    embedding: list[float],
    top_k: int,
    min_similarity: float,
    language: str | None = None,
    chunk_type: str | None = None,
    slow_ms: int | None = None,
) -> list[tuple[int, float]]:
    """Returns (chunk_id, similarity approx). Uses VECTOR_DISTANCE cosine."""
    binds: dict[str, Any] = {
        "pid": project_id,
        "k": top_k,
        "emb": embedding,
    }
    filt = ""
    if language:
        filt += " AND language = :lang "
        binds["lang"] = language[:64]
    if chunk_type:
        filt += " AND chunk_type = :ct "
        binds["ct"] = chunk_type[:32]
    sql = f"""
        SELECT id, VECTOR_DISTANCE(embedding, :emb, COSINE) AS dist
        FROM cs_code_chunks
        WHERE project_id = :pid AND embedding IS NOT NULL {filt}
        ORDER BY VECTOR_DISTANCE(embedding, :emb, COSINE)
        FETCH FIRST :k ROWS ONLY
    """
    out: list[tuple[int, float]] = []
    t0 = time.monotonic()
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.setinputsizes(emb=oracledb.DB_TYPE_VECTOR)
        try:
            cur.execute(sql, binds)
            for cid, dist in cur.fetchall():
                sim = 1.0 - float(dist) if dist is not None else 0.0
                if sim >= min_similarity:
                    out.append((int(cid), sim))
        except Exception as e:  # noqa: BLE001
            logger.exception("Vector search failed for project_id=%s", project_id)
            raise VectorSearchFailed(str(e)) from e
        cur.close()
    elapsed_ms = (time.monotonic() - t0) * 1000
    if slow_ms is not None and elapsed_ms >= slow_ms:
        logger.warning(
            "slow_vector_search project_id=%s ms=%.1f top_k=%s hits=%s",
            project_id,
            elapsed_ms,
            top_k,
            len(out),
        )
    return out


def exact_identifier_search(
    project_id: int,
    query: str,
    top_k: int,
) -> list[tuple[int, float]]:
    """Boost chunks that contain a prominent identifier-like token (exact substring)."""
    tokens = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{2,127}\b", query or "")
    if not tokens:
        return []
    tok = max(tokens, key=len).strip()
    if len(tok) < 3:
        return []
    tok = tok[:200]
    path_like = f"%{escape_like_pattern(tok.lower())}%"
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, 1.0 AS sc FROM cs_code_chunks
            WHERE project_id = :pid
              AND (
                INSTR(chunk_text, :tok) > 0
                OR LOWER(file_path) LIKE LOWER(:pat) ESCAPE '\\'
              )
            FETCH FIRST :k ROWS ONLY
            """,
            {"pid": project_id, "tok": tok, "pat": path_like, "k": top_k},
        )
        rows = [(int(r[0]), float(r[1])) for r in cur.fetchall()]
        cur.close()
    return rows


def get_ingestion_job_checkpoint(job_id: int) -> dict[str, Any]:
    with connection_ctx() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT checkpoint_json, metrics_json FROM cs_ingestion_jobs WHERE id = :id",
                {"id": job_id},
            )
        except Exception:  # noqa: BLE001
            cur.close()
            return {}
        row = cur.fetchone()
        cur.close()
    if not row:
        return {}
    out: dict[str, Any] = {}
    keys = ("checkpoint", "metrics")
    for i, key in enumerate(keys):
        raw = row[i]
        if raw is None:
            out[key] = {}
            continue
        s = raw.read() if hasattr(raw, "read") else str(raw)
        if not s:
            out[key] = {}
            continue
        try:
            out[key] = json.loads(s)
        except json.JSONDecodeError:
            out[key] = {}
    return out


def update_ingestion_job_checkpoint(job_id: int, checkpoint: dict[str, Any]) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE cs_ingestion_jobs
            SET checkpoint_json = :cj
            WHERE id = :id
            """,
            {"cj": json.dumps(checkpoint)[:12000], "id": job_id},
        )
        conn.commit()
        cur.close()


def update_ingestion_job_metrics(job_id: int, metrics: dict[str, Any]) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE cs_ingestion_jobs
            SET metrics_json = :mj
            WHERE id = :id
            """,
            {"mj": json.dumps(metrics)[:12000], "id": job_id},
        )
        conn.commit()
        cur.close()


def reset_ingestion_job_for_resume(job_id: int, project_id: int) -> bool:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE cs_ingestion_jobs
            SET status = 'running', completed_at = NULL, message = NULL
            WHERE id = :jid AND project_id = :pid AND status = 'failed'
            """,
            {"jid": job_id, "pid": project_id},
        )
        n = cur.rowcount
        conn.commit()
        cur.close()
    return n == 1


def text_search_oracle(
    project_id: int,
    query: str,
    top_k: int,
) -> list[tuple[int, float]]:
    """Oracle Text CONTAINS (boolean token query) when possible; LIKE supplements empty/error results."""
    out: list[tuple[int, float]] = []
    qstrip = (query or "").strip()
    contains_q = build_contains_boolean_query(qstrip)
    if qstrip:
        like_pat = f"%{escape_like_pattern(qstrip[:500])}%"
    else:
        like_pat = "%"

    def _run_like(cur: Any) -> list[tuple[int, float]]:
        cur.execute(
            """
            SELECT id, 1 AS sc FROM cs_code_chunks
            WHERE project_id = :pid AND UPPER(DBMS_LOB.SUBSTR(chunk_text, 4000, 1)) LIKE UPPER(:pat) ESCAPE '\\'
            FETCH FIRST :k ROWS ONLY
            """,
            {"pid": project_id, "pat": like_pat, "k": top_k},
        )
        return [(int(cid), float(sc)) for cid, sc in cur.fetchall()]

    with connection_ctx() as conn:
        cur = conn.cursor()
        if contains_q:
            try:
                cur.execute(
                    """
                    SELECT id, SCORE(1) AS sc
                    FROM cs_code_chunks
                    WHERE project_id = :pid AND CONTAINS(chunk_text, :q, 1) > 0
                    ORDER BY SCORE(1) DESC
                    FETCH FIRST :k ROWS ONLY
                    """,
                    {"pid": project_id, "q": contains_q, "k": top_k},
                )
                for cid, sc in cur.fetchall():
                    out.append((int(cid), float(sc) if sc is not None else 0.0))
            except Exception as e:  # noqa: BLE001
                logger.error(
                    "CONTAINS failed for project_id=%s; using LIKE: %s",
                    project_id,
                    e,
                    exc_info=True,
                )
                out.clear()
        if not out and qstrip:
            like_hits = _run_like(cur)
            seen = {cid for cid, _ in out}
            for cid, sc in like_hits:
                if cid not in seen:
                    out.append((cid, sc))
                    seen.add(cid)
        cur.close()
    return out


def fetch_chunks_by_ids(project_id: int, ids: Sequence[int]) -> dict[int, RetrievedChunk]:
    if not ids:
        return {}
    placeholders = ",".join([f":i{n}" for n in range(len(ids))])
    binds = {f"i{n}": ids[n] for n in range(len(ids))}
    binds["pid"] = project_id
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT id, project_id, file_path, language, chunk_type,
                   start_char, end_char, start_line, end_line,
                   DBMS_LOB.SUBSTR(chunk_text, 32000, 1) AS txt
            FROM cs_code_chunks
            WHERE project_id = :pid AND id IN ({placeholders})
            """,
            binds,
        )
        rows = cur.fetchall()
        cur.close()
    result: dict[int, RetrievedChunk] = {}
    for r in rows:
        cid = int(r[0])
        txt = r[9]
        if txt is None:
            t = ""
        elif hasattr(txt, "read"):
            t = txt.read()
        else:
            t = str(txt)
        result[cid] = RetrievedChunk(
            chunk_id=cid,
            project_id=int(r[1]),
            file_path=str(r[2]),
            language=str(r[3]) if r[3] else None,
            chunk_type=str(r[4]),
            start_char=int(r[5]),
            end_char=int(r[6]),
            start_line=int(r[7]) if r[7] is not None else None,
            end_line=int(r[8]) if r[8] is not None else None,
            text=t,
            merged_score=0.0,
        )
    return result


def insert_episodic(
    project_id: int,
    query: str,
    files_json: str,
    chunk_ids_json: str,
    summary: str,
) -> int:
    with connection_ctx() as conn:
        cur = conn.cursor()
        rid = cur.var(int)
        cur.execute(
            """
            INSERT INTO cs_episodic_memory (
              project_id, query_text, files_touched_json, chunk_ids_json, summary_clob
            ) VALUES (:pid, :q, :fj, :cj, :sm)
            RETURNING id INTO :rid
            """,
            {
                "pid": project_id,
                "q": query[:4000],
                "fj": files_json,
                "cj": chunk_ids_json,
                "sm": summary,
                "rid": rid,
            },
        )
        conn.commit()
        eid = int(rid.getvalue()[0])
        cur.close()
        return eid


def list_episodic(project_id: int, limit: int = 200) -> list[dict[str, Any]]:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, project_id, query_text, summary_clob, created_at
            FROM cs_episodic_memory
            WHERE project_id = :pid
            ORDER BY id DESC
            FETCH FIRST :lim ROWS ONLY
            """,
            {"pid": project_id, "lim": limit},
        )
        desc = [d[0].lower() for d in cur.description]
        rows = [dict(zip(desc, r)) for r in cur.fetchall()]
        cur.close()
    return rows


def delete_episodic(project_id: int, entry_id: int) -> bool:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM cs_episodic_memory WHERE project_id = :pid AND id = :id",
            {"pid": project_id, "id": entry_id},
        )
        n = cur.rowcount
        conn.commit()
        cur.close()
    return n >= 1


def clear_episodic(project_id: int) -> None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM cs_episodic_memory WHERE project_id = :pid", {"pid": project_id})
        conn.commit()
        cur.close()


def prune_episodic_memory(project_id: int, max_rows: int, retention_days: int) -> dict[str, int]:
    """Drop old rows by age and by excess count (newest max_rows kept)."""
    removed = 0
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            DELETE FROM cs_episodic_memory
            WHERE project_id = :pid
              AND created_at < SYSTIMESTAMP - NUMTODSINTERVAL(:days, 'DAY')
            """,
            {"pid": project_id, "days": max(0, retention_days)},
        )
        removed += cur.rowcount or 0
        cur.execute(
            """
            DELETE FROM cs_episodic_memory
            WHERE project_id = :pid
              AND id IN (
                SELECT id FROM (
                  SELECT id, ROW_NUMBER() OVER (ORDER BY id DESC) AS rn
                  FROM cs_episodic_memory
                  WHERE project_id = :pid2
                ) WHERE rn > :mx
              )
            """,
            {"pid": project_id, "pid2": project_id, "mx": max(1, max_rows)},
        )
        removed += cur.rowcount or 0
        conn.commit()
        cur.close()
    return {"removed": removed}


def insert_semantic(
    project_id: int, content: str, content_hash: str, embedding: list[float]
) -> int:
    """Insert or update by (project_id, content_hash) for deduplication."""
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.setinputsizes(emb=oracledb.DB_TYPE_VECTOR)
        cur.execute(
            """
            UPDATE cs_semantic_memory
            SET content_clob = :c, embedding = :emb, updated_at = SYSTIMESTAMP
            WHERE project_id = :pid AND content_hash = :h
            """,
            {"pid": project_id, "c": content, "h": content_hash, "emb": embedding},
        )
        rc = cur.rowcount
        if isinstance(rc, list):
            rc = rc[0] if rc else 0
        if rc and int(rc) >= 1:
            cur.execute(
                """
                SELECT id FROM cs_semantic_memory
                WHERE project_id = :pid AND content_hash = :h
                """,
                {"pid": project_id, "h": content_hash},
            )
            row = cur.fetchone()
            conn.commit()
            cur.close()
            return int(row[0]) if row else 0
        rid = cur.var(int)
        cur.execute(
            """
            INSERT INTO cs_semantic_memory (project_id, content_clob, content_hash, embedding)
            VALUES (:pid, :c, :h, :emb)
            RETURNING id INTO :rid
            """,
            {"pid": project_id, "c": content, "h": content_hash, "emb": embedding, "rid": rid},
        )
        conn.commit()
        sid = int(rid.getvalue()[0])
        cur.close()
    return sid


def get_semantic(project_id: int, memory_id: int) -> dict[str, Any] | None:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, project_id,
                   DBMS_LOB.SUBSTR(content_clob, 32000, 1) AS c,
                   created_at, updated_at
            FROM cs_semantic_memory WHERE project_id = :pid AND id = :id
            """,
            {"pid": project_id, "id": memory_id},
        )
        row = cur.fetchone()
        cur.close()
        if not row:
            return None
        return {
            "id": int(row[0]),
            "project_id": int(row[1]),
            "content": str(row[2] or ""),
            "created_at": row[3],
            "updated_at": row[4],
        }


def list_semantic(project_id: int, limit: int = 500) -> list[dict[str, Any]]:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, project_id,
                   DBMS_LOB.SUBSTR(content_clob, 32000, 1) AS c,
                   created_at, updated_at
            FROM cs_semantic_memory
            WHERE project_id = :pid
            ORDER BY id DESC
            FETCH FIRST :lim ROWS ONLY
            """,
            {"pid": project_id, "lim": limit},
        )
        rows = []
        for r in cur.fetchall():
            rows.append(
                {
                    "id": int(r[0]),
                    "project_id": int(r[1]),
                    "content": str(r[2] or ""),
                    "created_at": r[3],
                    "updated_at": r[4],
                }
            )
        cur.close()
    return rows


def update_semantic(
    project_id: int, memory_id: int, content: str, content_hash: str, embedding: list[float]
) -> bool:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.setinputsizes(emb=oracledb.DB_TYPE_VECTOR)
        cur.execute(
            """
            UPDATE cs_semantic_memory
            SET content_clob = :c, content_hash = :h, embedding = :emb,
                updated_at = SYSTIMESTAMP
            WHERE project_id = :pid AND id = :id
            """,
            {"c": content, "h": content_hash, "emb": embedding, "pid": project_id, "id": memory_id},
        )
        n = cur.rowcount
        conn.commit()
        cur.close()
    return n == 1


def delete_semantic(project_id: int, memory_id: int) -> bool:
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM cs_semantic_memory WHERE project_id = :pid AND id = :id",
            {"pid": project_id, "id": memory_id},
        )
        n = cur.rowcount
        conn.commit()
        cur.close()
    return n == 1


def fetch_semantic_by_ids(project_id: int, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    placeholders = ",".join([f":s{n}" for n in range(len(ids))])
    binds: dict[str, Any] = {f"s{n}": ids[n] for n in range(len(ids))}
    binds["pid"] = project_id
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT id, DBMS_LOB.SUBSTR(content_clob, 32000, 1) AS c, created_at, updated_at
            FROM cs_semantic_memory
            WHERE project_id = :pid AND id IN ({placeholders})
            """,
            binds,
        )
        rows = cur.fetchall()
        cur.close()
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        out[int(r[0])] = {
            "id": int(r[0]),
            "content": str(r[1] or ""),
            "created_at": r[2],
            "updated_at": r[3],
        }
    return out


def search_semantic_keyword(project_id: int, q: str, limit: int = 50) -> list[dict[str, Any]]:
    qs = (q or "").strip()[:500]
    pat = f"%{escape_like_pattern(qs)}%" if qs else "%"
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, DBMS_LOB.SUBSTR(content_clob, 32000, 1) AS c, created_at, updated_at
            FROM cs_semantic_memory
            WHERE project_id = :pid AND UPPER(DBMS_LOB.SUBSTR(content_clob, 4000, 1)) LIKE UPPER(:pat) ESCAPE '\\'
            FETCH FIRST :lim ROWS ONLY
            """,
            {"pid": project_id, "pat": pat, "lim": limit},
        )
        rows = [
            {"id": int(r[0]), "content": str(r[1] or ""), "created_at": r[2], "updated_at": r[3]}
            for r in cur.fetchall()
        ]
        cur.close()
    return rows


def search_semantic_vector(
    project_id: int, embedding: list[float], top_k: int, min_similarity: float
) -> list[tuple[int, float]]:
    out: list[tuple[int, float]] = []
    with connection_ctx() as conn:
        cur = conn.cursor()
        cur.setinputsizes(emb=oracledb.DB_TYPE_VECTOR)
        try:
            cur.execute(
                """
                SELECT id, VECTOR_DISTANCE(embedding, :emb, COSINE) AS dist
                FROM cs_semantic_memory
                WHERE project_id = :pid AND embedding IS NOT NULL
                ORDER BY VECTOR_DISTANCE(embedding, :emb, COSINE)
                FETCH FIRST :k ROWS ONLY
                """,
                {"pid": project_id, "emb": embedding, "k": top_k},
            )
            for mid, dist in cur.fetchall():
                sim = 1.0 - float(dist) if dist is not None else 0.0
                if sim >= min_similarity:
                    out.append((int(mid), sim))
        except Exception as e:  # noqa: BLE001
            logger.exception("Semantic vector search failed project_id=%s", project_id)
            raise SemanticVectorSearchFailed(str(e)) from e
        cur.close()
    return out

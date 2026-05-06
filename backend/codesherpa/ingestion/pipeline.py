"""Idempotent ingestion: skip unchanged files, batch embeddings, checkpoint + metrics."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from codesherpa.config import Settings, get_settings
from codesherpa.database import repo
from codesherpa.embeddings.service import EmbeddingService
from codesherpa.ingestion.walker import iter_source_files, read_file_safe
from codesherpa.models.schemas import ChunkType
from codesherpa.parsing.chunker import chunk_source_file
from codesherpa.parsing.languages import detect_language
from codesherpa.utils.hashing import sha256_text

logger = logging.getLogger(__name__)


def _chunk_type_value(ct: ChunkType) -> str:
    return "class" if ct == ChunkType.class_ else ct.value


def _sorted_source_paths(root_path: Path, settings: Settings) -> list[Path]:
    paths = list(iter_source_files(root_path, settings))
    paths.sort(key=lambda p: str(p.relative_to(root_path)).replace("\\", "/"))
    return paths


def run_ingestion_job(
    project_id: int,
    root: str | Path,
    settings: Settings | None = None,
    embedder: EmbeddingService | None = None,
    job_id: int | None = None,
) -> int:
    """
    Run ingestion synchronously. Returns job_id.
    Caller must have acquired ingestion lock.
    """
    s = settings or get_settings()
    emb = embedder or EmbeddingService(s)
    root_path = Path(root).resolve()
    job_id = job_id if job_id is not None else repo.create_ingestion_job(project_id)

    def emit(event_type: str, payload: dict) -> None:
        repo.append_ingestion_event(job_id, event_type, payload)

    files_processed = 0
    chunks_created = 0
    failures = 0

    state = repo.get_ingestion_job_checkpoint(job_id)
    checkpoint: dict = dict(state.get("checkpoint") or {})
    completed_rels: set[str] = set(checkpoint.get("completed_rels") or [])
    if checkpoint.get("root") and checkpoint["root"] != str(root_path):
        logger.warning(
            "Ingestion job %s checkpoint root mismatch (was %s, now %s); resetting resume set",
            job_id,
            checkpoint.get("root"),
            root_path,
        )
        completed_rels = set()

    wall0 = time.monotonic()
    emit(
        "start",
        {"root": str(root_path), "project_id": project_id, "resume": len(completed_rels) > 0},
    )

    job_t0 = time.monotonic()
    lock_status = "completed"

    def flush_progress(*, force_metrics: bool = False) -> None:
        nonlocal files_processed, chunks_created, failures
        elapsed = max(time.monotonic() - wall0, 1e-6)
        metrics = {
            "files_processed": files_processed,
            "chunks_created": chunks_created,
            "failures": failures,
            "files_per_sec": round(files_processed / elapsed, 4),
            "chunks_per_sec": round(chunks_created / elapsed, 4),
            "elapsed_sec": round(elapsed, 3),
        }
        checkpoint["completed_rels"] = sorted(completed_rels)
        checkpoint["root"] = str(root_path)
        repo.update_ingestion_job_checkpoint(job_id, checkpoint)
        if force_metrics or files_processed % max(1, s.ingestion_checkpoint_every_n_files) == 0:
            repo.update_ingestion_job_metrics(job_id, metrics)
            emit("metrics", metrics)

    try:
        if not root_path.is_dir():
            raise FileNotFoundError(f"Source path is not a directory: {root_path}")

        for path in _sorted_source_paths(root_path, s):
            rel = str(path.relative_to(root_path)).replace("\\", "/")
            if rel in completed_rels:
                emit("file_resumed_skip", {"path": rel})
                continue
            try:
                text, err = read_file_safe(path)
                if text is None:
                    failures += 1
                    emit("file_skipped", {"path": rel, "reason": err or "unknown"})
                    continue
                file_hash = sha256_text(text)
                lang = detect_language(rel)
                existing = repo.get_file_by_path(project_id, rel)
                if existing and existing.content_hash == file_hash:
                    emit("file_unchanged", {"path": rel})
                    files_processed += 1
                    completed_rels.add(rel)
                    if files_processed % max(1, s.ingestion_checkpoint_every_n_files) == 0:
                        flush_progress()
                    continue

                records = chunk_source_file(rel, text)
                if not records:
                    failures += 1
                    emit("file_empty_chunks", {"path": rel})
                    continue

                fid = repo.upsert_file_row(
                    project_id,
                    rel,
                    lang,
                    path.stat().st_size,
                    file_hash,
                )

                texts = [r.text for r in records]
                batch_size = max(1, s.ingestion_batch_embed)
                insert_rows: list[
                    tuple[
                        int, str, str, str, int, int, int | None, int | None, str, str, list[float]
                    ]
                ] = []
                for i in range(0, len(texts), batch_size):
                    batch = texts[i : i + batch_size]
                    vecs = emb.embed_code_texts(batch)
                    for j, rec in enumerate(records[i : i + batch_size]):
                        vec = vecs[j].tolist()
                        insert_rows.append(
                            (
                                fid,
                                rec.file_path,
                                rec.language,
                                _chunk_type_value(rec.chunk_type),
                                rec.start_char,
                                rec.end_char,
                                rec.start_line,
                                rec.end_line,
                                rec.text,
                                rec.content_hash,
                                vec,
                            )
                        )
                    emit(
                        "embed_batch",
                        {"path": rel, "batch": i // batch_size, "size": len(batch)},
                    )

                repo.replace_file_chunks_atomic(project_id, fid, insert_rows)
                chunks_created += len(insert_rows)
                files_processed += 1
                completed_rels.add(rel)
                emit(
                    "file_done",
                    {"path": rel, "chunks": len(insert_rows), "language": lang},
                )
                if files_processed % max(1, s.ingestion_checkpoint_every_n_files) == 0:
                    flush_progress()
            except Exception as e:  # noqa: BLE001
                failures += 1
                logger.exception("Ingestion failed for %s", rel)
                emit("file_error", {"path": rel, "error": str(e)})

        flush_progress(force_metrics=True)

        fc, cc = repo.count_project_files_chunks(project_id)
        repo.update_project_stats(
            project_id,
            fc,
            cc,
            datetime.now(timezone.utc),
            "completed",
        )
        repo.complete_ingestion_job(
            job_id, "completed", None, files_processed, chunks_created, failures
        )
        emit(
            "complete",
            {
                "files_processed": files_processed,
                "chunks_created": chunks_created,
                "failures": failures,
                "file_count": fc,
                "chunk_count": cc,
            },
        )
        elapsed = max(time.monotonic() - job_t0, 1e-6)
        logger.info(
            "ingestion_metrics status=completed project_id=%s job_id=%s files=%s chunks=%s "
            "failures=%s elapsed_sec=%.2f files_per_sec=%.3f chunks_per_sec=%.3f",
            project_id,
            job_id,
            files_processed,
            chunks_created,
            failures,
            elapsed,
            files_processed / elapsed,
            chunks_created / elapsed,
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("Ingestion job failed")
        lock_status = "failed"
        elapsed = max(time.monotonic() - job_t0, 1e-6)
        logger.info(
            "ingestion_metrics status=failed project_id=%s job_id=%s files=%s chunks=%s "
            "failures=%s elapsed_sec=%.2f error=%s",
            project_id,
            job_id,
            files_processed,
            chunks_created,
            failures,
            elapsed,
            str(e)[:500],
        )
        flush_progress(force_metrics=True)
        fc, cc = repo.count_project_files_chunks(project_id)
        repo.complete_ingestion_job(
            job_id, "failed", str(e), files_processed, chunks_created, failures
        )
        repo.update_project_stats(project_id, fc, cc, None, "failed")
        emit("error", {"message": str(e)})
        raise
    finally:
        repo.release_ingestion_lock(project_id, lock_status)

    return job_id

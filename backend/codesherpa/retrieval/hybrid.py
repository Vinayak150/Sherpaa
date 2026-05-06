"""Hybrid retrieval: vector + full-text + exact identifier, RRF merge."""

from __future__ import annotations

import logging
from typing import Any, Sequence

from codesherpa.config import Settings, get_settings
from codesherpa.database import repo
from codesherpa.database.exceptions import VectorSearchFailed
from codesherpa.embeddings.service import EmbeddingService
from codesherpa.models.schemas import RetrievedChunk

logger = logging.getLogger(__name__)


def _rrf_merge(
    vector_ids: Sequence[tuple[int, float]],
    text_ids: Sequence[tuple[int, float]],
    k: int,
) -> dict[int, float]:
    scores: dict[int, float] = {}
    for rank, (cid, _) in enumerate(vector_ids):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
    for rank, (cid, _) in enumerate(text_ids):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
    return scores


def hybrid_search(
    project_id: int,
    query: str,
    settings: Settings | None = None,
    embedder: EmbeddingService | None = None,
    language: str | None = None,
    chunk_type: str | None = None,
    retrieval_warnings: list[str] | None = None,
    debug: dict[str, Any] | None = None,
) -> tuple[list[RetrievedChunk], bool]:
    """
    Returns (ranked chunks, confident).
    If debug dict is provided, fills ranks, raw scores, and timing hints.
    """
    if not (query or "").strip():
        return [], False
    s = settings or get_settings()
    rw = retrieval_warnings if retrieval_warnings is not None else []
    dbg = debug
    emb = embedder or EmbeddingService(s)
    qv: list[float] | None = None
    try:
        qv = emb.embed_queries([query])[0].tolist()
    except Exception as e:  # noqa: BLE001 — degrade to text + exact
        logger.warning("Hybrid retrieval: query embedding failed for project %s: %s", project_id, e)
        rw.append(f"embedding_unavailable:{e}")

    rrf_k = max(1, s.retrieval_rrf_k)

    vec_hits: list[tuple[int, float]] = []
    if qv is not None:
        try:
            vec_hits = repo.vector_search(
                project_id,
                qv,
                s.retrieval_vector_top_k,
                s.retrieval_min_similarity,
                language=language,
                chunk_type=chunk_type,
                slow_ms=s.retrieval_explain_slow_ms,
            )
        except VectorSearchFailed as e:
            logger.error("Hybrid retrieval: vector leg failed for project %s: %s", project_id, e)
            rw.append(f"vector_search_unavailable:{e}")
            vec_hits = []
    text_hits = repo.text_search_oracle(project_id, query, s.retrieval_text_top_k)
    exact_hits = repo.exact_identifier_search(project_id, query, s.retrieval_text_top_k)

    vec_map = {cid: sim for cid, sim in vec_hits}
    text_map = {cid: sc for cid, sc in text_hits}
    exact_map = {cid: sc for cid, sc in exact_hits}

    merged = _rrf_merge(vec_hits, text_hits, rrf_k)
    boost = max(0.0, s.retrieval_exact_identifier_boost)
    for cid, _sc in exact_hits:
        merged[cid] = merged.get(cid, 0.0) + boost

    if not merged:
        return [], False

    ids_sorted = sorted(merged.keys(), key=lambda i: merged[i], reverse=True)[
        : s.retrieval_merge_top_n
    ]
    rows = repo.fetch_chunks_by_ids(project_id, ids_sorted)
    out: list[RetrievedChunk] = []
    confident = False
    rank_detail: list[dict[str, Any]] = []
    for _rank, cid in enumerate(ids_sorted):
        ch = rows.get(cid)
        if not ch:
            continue
        vs = vec_map.get(cid)
        ts = text_map.get(cid)
        es = exact_map.get(cid)
        ch.vector_score = vs
        ch.text_score = ts
        ch.merged_score = merged[cid]
        out.append(ch)
        if vs is not None and vs >= s.retrieval_min_similarity:
            confident = True
        if ts is not None and ts > 0:
            confident = True
        if es is not None:
            confident = True
        rank_detail.append(
            {
                "chunk_id": cid,
                "file_path": ch.file_path,
                "rrf_score": round(merged[cid], 6),
                "vector_sim": vs,
                "text_score": ts,
                "exact_hit": es is not None,
            }
        )
    if not confident and out:
        if text_hits or exact_hits:
            confident = True

    if dbg is not None:
        dbg["rrf_k"] = rrf_k
        dbg["exact_boost"] = boost
        dbg["vector_hits"] = len(vec_hits)
        dbg["text_hits"] = len(text_hits)
        dbg["exact_hits"] = len(exact_hits)
        dbg["ranks"] = rank_detail[:25]

    return out, confident


def format_context_for_llm(chunks: Sequence[RetrievedChunk], max_chars: int = 24000) -> str:
    parts: list[str] = []
    used = 0
    for c in chunks:
        header = (
            f"--- File: {c.file_path} ({c.chunk_type}, lines {c.start_line}-{c.end_line}) ---\n"
        )
        block = header + c.text + "\n"
        if used + len(block) > max_chars:
            break
        parts.append(block)
        used += len(block)
    return "\n".join(parts)

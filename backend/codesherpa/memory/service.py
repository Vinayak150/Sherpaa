"""Episodic and semantic memory orchestration (Oracle-backed)."""

from __future__ import annotations

import json
import logging
from typing import Any

from codesherpa.config import Settings, get_settings
from codesherpa.database import repo
from codesherpa.database.exceptions import SemanticVectorSearchFailed
from codesherpa.embeddings.service import EmbeddingService
from codesherpa.retrieval.hybrid import _rrf_merge
from codesherpa.utils.hashing import sha256_text

logger = logging.getLogger(__name__)


class MemoryService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._embedder = EmbeddingService(self._settings)

    def record_episode(
        self,
        project_id: int,
        query: str,
        files: list[str],
        chunk_ids: list[int],
        summary: str,
    ) -> int:
        eid = repo.insert_episodic(
            project_id,
            query,
            json.dumps(files),
            json.dumps(chunk_ids),
            summary,
        )
        repo.prune_episodic_memory(
            project_id,
            self._settings.episodic_max_entries,
            self._settings.episodic_retention_days,
        )
        return eid

    def semantic_context_block(self, project_id: int, max_items: int = 12) -> str:
        rows = repo.list_semantic(project_id, limit=max_items)
        if not rows:
            return ""
        parts = [f"- {r['content'][:2000]}" for r in rows[:max_items]]
        return "Project context (semantic memory):\n" + "\n".join(parts)

    def episodic_context_block(self, project_id: int, max_items: int = 6) -> str:
        rows = repo.list_episodic(project_id, limit=max_items)
        if not rows:
            return ""
        parts = []
        for r in rows[:max_items]:
            q = r.get("query_text", "")
            s = r.get("summary_clob") or ""
            parts.append(f"- Q: {q}\n  Summary: {s[:500]}")
        return "Recent exploration (episodic memory):\n" + "\n".join(parts)

    def add_semantic(self, project_id: int, content: str) -> int:
        h = sha256_text(content)
        emb = self._embedder.embed_code_texts([content])[0].tolist()
        return repo.insert_semantic(project_id, content, h, emb)

    def search_memory_hybrid(self, project_id: int, query: str) -> dict[str, Any]:
        """Keyword + vector over semantic table, RRF-merged."""
        kw = repo.search_semantic_keyword(project_id, query, limit=40)
        kw_ranked = [(int(r["id"]), 1.0 / (i + 2)) for i, r in enumerate(kw)]
        qv: list[float] | None = None
        vec_err: str | None = None
        try:
            qv = self._embedder.embed_queries([query])[0].tolist()
        except Exception as e:  # noqa: BLE001
            logger.warning("Memory hybrid: query embedding failed: %s", e)
            vec_err = f"embedding_unavailable:{e}"
        vec_hits: list[tuple[int, float]] = []
        if qv is not None:
            try:
                vec_hits = repo.search_semantic_vector(
                    project_id,
                    qv,
                    top_k=30,
                    min_similarity=self._settings.retrieval_min_similarity,
                )
            except SemanticVectorSearchFailed as e:
                vec_err = (vec_err + ";" if vec_err else "") + str(e)
        rrf_k = max(1, self._settings.retrieval_rrf_k)
        merged = _rrf_merge(vec_hits, kw_ranked, rrf_k)
        top_ids = sorted(merged.keys(), key=lambda i: merged[i], reverse=True)[:25]
        by_id = repo.fetch_semantic_by_ids(project_id, top_ids)
        ranked: list[dict[str, Any]] = []
        for mid in top_ids:
            row = by_id.get(mid)
            if not row:
                continue
            ranked.append(
                {
                    "id": mid,
                    "score": round(merged[mid], 6),
                    "content": row["content"][:2000],
                }
            )
        return {
            "ranked": ranked,
            "keyword_hits": len(kw),
            "vector_hits": len(vec_hits),
            "vector_error": vec_err,
        }

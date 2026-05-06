"""Regression tests for hybrid retrieval (no Oracle)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from codesherpa.models.schemas import RetrievedChunk
from codesherpa.retrieval.hybrid import hybrid_search


def test_hybrid_empty_query_returns_empty():
    chunks, confident = hybrid_search(1, "   ", settings=MagicMock())
    assert chunks == []
    assert confident is False


def test_hybrid_no_results_when_all_legs_empty():
    s = MagicMock()
    s.retrieval_rrf_k = 60
    s.retrieval_vector_top_k = 10
    s.retrieval_text_top_k = 10
    s.retrieval_min_similarity = 0.0
    s.retrieval_merge_top_n = 10
    s.retrieval_explain_slow_ms = None
    s.retrieval_exact_identifier_boost = 3.0
    with (
        patch("codesherpa.retrieval.hybrid.repo.vector_search", return_value=[]),
        patch("codesherpa.retrieval.hybrid.repo.text_search_oracle", return_value=[]),
        patch("codesherpa.retrieval.hybrid.repo.exact_identifier_search", return_value=[]),
        patch("codesherpa.retrieval.hybrid.repo.fetch_chunks_by_ids", return_value={}),
        patch("codesherpa.retrieval.hybrid.EmbeddingService") as emb_cls,
    ):
        emb_cls.return_value.embed_queries.return_value = [MagicMock()]
        emb_cls.return_value.embed_queries.return_value[0].tolist.return_value = [0.0] * 768
        chunks, confident = hybrid_search(1, "anything", settings=s)
    assert chunks == []
    assert confident is False


def test_exact_identifier_boost_prefers_matching_chunk():
    """Chunk 42 appears in exact leg; should rank at top after boost vs pure vector-only."""
    settings = MagicMock()
    settings.retrieval_vector_top_k = 10
    settings.retrieval_text_top_k = 10
    settings.retrieval_min_similarity = 0.0
    settings.retrieval_merge_top_n = 5
    settings.retrieval_rrf_k = 60
    settings.retrieval_exact_identifier_boost = 5.0
    settings.retrieval_explain_slow_ms = None

    ch42 = RetrievedChunk(
        chunk_id=42,
        project_id=1,
        file_path="src/auth_service.py",
        language="python",
        chunk_type="class",
        start_char=0,
        end_char=10,
        start_line=10,
        end_line=20,
        text="class AuthMiddleware",
        merged_score=0.0,
    )
    ch7 = RetrievedChunk(
        chunk_id=7,
        project_id=1,
        file_path="other.py",
        language="python",
        chunk_type="module",
        start_char=0,
        end_char=5,
        start_line=1,
        end_line=2,
        text="x=1",
        merged_score=0.0,
    )

    with (
        patch(
            "codesherpa.retrieval.hybrid.repo.vector_search",
            return_value=[(7, 0.99), (42, 0.5)],
        ),
        patch("codesherpa.retrieval.hybrid.repo.text_search_oracle", return_value=[]),
        patch(
            "codesherpa.retrieval.hybrid.repo.exact_identifier_search",
            return_value=[(42, 1.0)],
        ),
        patch(
            "codesherpa.retrieval.hybrid.repo.fetch_chunks_by_ids",
            return_value={42: ch42, 7: ch7},
        ),
        patch("codesherpa.retrieval.hybrid.EmbeddingService") as emb_cls,
    ):
        emb_cls.return_value.embed_queries.return_value = [MagicMock()]
        emb_cls.return_value.embed_queries.return_value[0].tolist.return_value = [0.0] * 768
        chunks, _ = hybrid_search(1, "AuthMiddleware", settings=settings)

    assert chunks, "expected merged hits"
    assert chunks[0].chunk_id == 42

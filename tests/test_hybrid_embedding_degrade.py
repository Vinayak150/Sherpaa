"""Hybrid search degrades when the embedder fails (no vector leg)."""

from __future__ import annotations

from codesherpa.models.schemas import RetrievedChunk
from codesherpa.retrieval.hybrid import hybrid_search


def test_hybrid_text_only_when_embedding_fails(monkeypatch) -> None:
    def _no_vector(*_a, **_k):
        raise AssertionError("vector_search should not run without a query vector")

    def _text_hits(_pid, _q, _k):
        return [(1, 2.0)]

    def _exact_hits(*_a, **_k):
        return []

    ch = RetrievedChunk(
        chunk_id=1,
        project_id=1,
        file_path="a.py",
        language="python",
        chunk_type="code",
        start_char=0,
        end_char=10,
        start_line=1,
        end_line=2,
        text="x",
        merged_score=0.0,
    )

    def _fetch(_pid, ids):
        return {i: ch for i in ids if i == 1}

    monkeypatch.setattr("codesherpa.retrieval.hybrid.repo.vector_search", _no_vector)
    monkeypatch.setattr("codesherpa.retrieval.hybrid.repo.text_search_oracle", _text_hits)
    monkeypatch.setattr("codesherpa.retrieval.hybrid.repo.exact_identifier_search", _exact_hits)
    monkeypatch.setattr("codesherpa.retrieval.hybrid.repo.fetch_chunks_by_ids", _fetch)

    class BoomEmb:
        def embed_queries(self, _queries):
            raise RuntimeError("simulated load failure")

    warnings: list[str] = []
    chunks, confident = hybrid_search(
        1,
        "hello world",
        embedder=BoomEmb(),
        retrieval_warnings=warnings,
    )
    assert any("embedding_unavailable" in w for w in warnings)
    assert chunks and chunks[0].chunk_id == 1
    assert confident

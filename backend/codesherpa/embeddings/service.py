"""CodeRankEmbed via sentence-transformers — query prefix per model card."""

from __future__ import annotations

import logging
import threading
from functools import lru_cache
from typing import Sequence

import numpy as np
from sentence_transformers import SentenceTransformer

from codesherpa.config import Settings, get_settings

logger = logging.getLogger(__name__)

# Versioned — must match nomic-ai/CodeRankEmbed README
QUERY_TASK_PREFIX = "Represent this query for searching relevant code: "

_model_lock = threading.Lock()
_model: SentenceTransformer | None = None
_model_key: tuple[str, str] | None = None


def _load_model(settings: Settings) -> SentenceTransformer:
    global _model, _model_key
    key = (settings.embedding_model, settings.embedding_device)
    with _model_lock:
        if _model is not None and _model_key == key:
            return _model
        logger.info(
            "Loading embedding model %s on %s", settings.embedding_model, settings.embedding_device
        )
        try:
            m = SentenceTransformer(
                settings.embedding_model,
                trust_remote_code=True,
                device=settings.embedding_device,
            )
        except Exception as e:  # noqa: BLE001 — surface a single operator-facing error
            logger.exception("Embedding model load failed")
            raise RuntimeError(
                f"Could not load embedding model {settings.embedding_model!r}: {e}. "
                "Check HF_HOME/cache disk space, network access to Hugging Face, "
                "CUDA/device settings (EMBEDDING_DEVICE), and model name."
            ) from e
        _model = m
        _model_key = key
        return m


def reset_embedding_model_for_tests() -> None:
    global _model, _model_key
    with _model_lock:
        _model = None
        _model_key = None


class EmbeddingService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._dim_verified = False

    def model(self) -> SentenceTransformer:
        return _load_model(self._settings)

    def _assert_embedding_dimension(self, vecs: np.ndarray) -> None:
        if vecs.size == 0:
            return
        d = int(vecs.shape[-1])
        expected = self._settings.embedding_dimension
        if d != expected:
            raise ValueError(
                f"Embedding model output dimension is {d} but EMBEDDING_DIMENSION={expected} "
                "(must match Oracle VECTOR column size; set EMBEDDING_DIMENSION in .env)."
            )
        self._dim_verified = True

    def embed_code_texts(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.array([], dtype=np.float32).reshape(0, self._settings.embedding_dimension)
        vecs = self.model().encode(
            list(texts),
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        arr = np.asarray(vecs, dtype=np.float32)
        if not self._dim_verified:
            self._assert_embedding_dimension(arr)
        return arr

    def embed_queries(self, queries: Sequence[str]) -> np.ndarray:
        prefixed = [QUERY_TASK_PREFIX + q for q in queries]
        return self.embed_code_texts(prefixed)

    def embedding_dimension(self) -> int:
        return int(self.model().get_sentence_embedding_dimension())


@lru_cache
def get_embedding_service() -> EmbeddingService:
    return EmbeddingService()

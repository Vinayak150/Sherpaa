"""Unit-level ingestion checks without Oracle (mocked repo)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture()
def tiny_repo(tmp_path: Path) -> Path:
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("y = 2\n")
    return tmp_path


def test_pipeline_skips_checkpointed_files(tiny_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from codesherpa.config import clear_settings_cache, get_settings

    clear_settings_cache()
    monkeypatch.setenv("INGESTION_CHECKPOINT_EVERY_N_FILES", "1")
    clear_settings_cache()

    calls: list[str] = []

    def fake_checkpoint(_job_id: int) -> dict:
        return {"checkpoint": {"completed_rels": ["a.py"], "root": str(tiny_repo.resolve())}}

    mock = MagicMock()
    mock.get_ingestion_job_checkpoint.side_effect = fake_checkpoint
    mock.try_acquire_ingestion_lock = MagicMock(return_value=True)
    mock.append_ingestion_event = MagicMock()
    mock.get_file_by_path.return_value = None
    mock.upsert_file_row.return_value = 1
    mock.replace_file_chunks_atomic = MagicMock()
    mock.update_ingestion_job_checkpoint = MagicMock()
    mock.update_ingestion_job_metrics = MagicMock()
    mock.count_project_files_chunks.return_value = (2, 2)
    mock.update_project_stats = MagicMock()
    mock.complete_ingestion_job = MagicMock()
    mock.release_ingestion_lock = MagicMock()

    class _Vec:
        def tolist(self) -> list[float]:
            return [0.0] * 768

    class StubEmb:
        def embed_code_texts(self, texts: list[str]):
            return [_Vec() for _ in texts]

    with patch("codesherpa.ingestion.pipeline.repo", mock):
        from codesherpa.ingestion.pipeline import run_ingestion_job

        run_ingestion_job(1, tiny_repo, job_id=99, embedder=StubEmb(), settings=get_settings())

    events = [c.args[1] for c in mock.append_ingestion_event.call_args_list]
    types = [e for e in events]
    assert "file_resumed_skip" in types
    mock.replace_file_chunks_atomic.assert_called()

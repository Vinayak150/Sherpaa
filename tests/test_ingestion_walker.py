from pathlib import Path

from codesherpa.ingestion.walker import iter_source_files, read_file_safe


def test_iter_skips_node_modules(tmp_path: Path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("a")
    (tmp_path / "ok.py").write_text("print(1)")
    files = list(iter_source_files(tmp_path))
    assert len(files) == 1
    assert files[0].name == "ok.py"


def test_read_binary_skipped(tmp_path: Path):
    p = tmp_path / "b.bin"
    p.write_bytes(b"\x00\x01\xff")
    text, err = read_file_safe(p)
    assert text is None

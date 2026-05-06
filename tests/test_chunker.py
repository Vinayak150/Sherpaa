from codesherpa.models.schemas import ChunkType
from codesherpa.parsing.chunker import chunk_python, chunk_source_file


def test_python_function_chunks():
    src = '''
def foo():
    return 1

class Bar:
    def baz(self):
        return 2
'''
    chunks = chunk_python("m.py", src)
    types = {c.chunk_type for c in chunks}
    assert ChunkType.function in types or ChunkType.class_ in types


def test_python_syntax_error_fallback():
    src = "def broken(\n"
    chunks = chunk_python("bad.py", src)
    assert len(chunks) >= 1
    assert chunks[0].chunk_type == ChunkType.module


def test_markdown_sections():
    src = "# A\n\nbody\n\n# B\n\nmore\n"
    chunks = chunk_source_file("x.md", src)
    assert len(chunks) >= 2

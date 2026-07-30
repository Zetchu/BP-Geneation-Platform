"""
Tests for the file-RAG chunker (`file_rag_service._chunk_text`).

Pure-function tests — embedding/Neo4j paths are exercised by the live smoke
harness, not unit tests. Run:  ``python -m pytest tests/test_file_rag.py``
"""

from app.services.file_rag_service import CHUNK_SIZE, _chunk_text


def test_empty_and_whitespace():
    assert _chunk_text("") == []
    assert _chunk_text("   \n\n  ") == []


def test_short_text_single_chunk():
    text = "One short paragraph about revenue."
    assert _chunk_text(text) == [text]


def test_long_text_chunks_cover_everything():
    paras = [f"Paragraph {i}: " + ("fact " * 60) for i in range(20)]
    text = "\n\n".join(paras)
    chunks = _chunk_text(text)
    assert len(chunks) > 1
    # Every chunk respects the size bound (+ small tolerance for separators).
    assert all(len(c) <= CHUNK_SIZE + 10 for c in chunks)
    # No content dropped: every paragraph label appears in some chunk.
    joined = "\n".join(chunks)
    for i in range(20):
        assert f"Paragraph {i}:" in joined


def test_chunks_prefer_paragraph_boundaries():
    text = ("A" * 800) + "\n\n" + ("B" * 800)
    chunks = _chunk_text(text)
    # First chunk should break at the paragraph boundary, not mid-B.
    assert chunks[0].rstrip().endswith("A")


def test_overlap_between_consecutive_chunks():
    text = "word " * 2000
    chunks = _chunk_text(text)
    assert len(chunks) >= 2
    # Consecutive chunks share some content (the overlap window).
    tail = chunks[0][-50:]
    assert tail.strip().split()[0] in chunks[1][:300]

import pickle
from types import SimpleNamespace

import numpy as np
import pytest

from backend.app.rag import vectorstore


@pytest.fixture
def isolated_vector_store(tmp_path, monkeypatch):
    kb_dir = tmp_path / "kb"
    kb_dir.mkdir()
    (kb_dir / "health.md").write_text("# Health\n\nMedical camps provide care.", encoding="utf-8")
    index_dir = tmp_path / "vectorstore"

    monkeypatch.setattr(vectorstore, "settings", SimpleNamespace(kb_path=kb_dir))
    monkeypatch.setattr(vectorstore, "INDEX_DIR", index_dir)
    monkeypatch.setattr(vectorstore, "INDEX_FILE", index_dir / "index.faiss")
    monkeypatch.setattr(vectorstore, "META_FILE", index_dir / "meta.pkl")
    monkeypatch.setattr(
        vectorstore,
        "embed_texts",
        lambda texts: np.asarray(
            [[float(i + 1), float(len(text))] for i, text in enumerate(texts)],
            dtype="float32",
        ),
    )
    monkeypatch.setattr(vectorstore, "_store", None)
    yield index_dir
    vectorstore._store = None


@pytest.mark.parametrize("corrupt_index", [False, True])
def test_missing_or_corrupt_index_is_rebuilt(isolated_vector_store, corrupt_index):
    if corrupt_index:
        vectorstore.INDEX_DIR.mkdir()
        vectorstore.INDEX_FILE.write_bytes(b"not a FAISS index")
        vectorstore.META_FILE.write_bytes(pickle.dumps([]))

    store = vectorstore.get_vector_store()

    assert store.is_ready
    assert vectorstore.INDEX_FILE.exists()
    assert vectorstore.META_FILE.exists()
    assert store.index.ntotal == len(store.chunks) > 0


def test_valid_index_is_loaded_without_rebuilding(isolated_vector_store, monkeypatch):
    original = vectorstore.get_vector_store()
    monkeypatch.setattr(vectorstore, "_store", None)

    def fail_if_rebuilt(self, kb_dir=None):
        raise AssertionError("A valid persisted index should be reused.")

    monkeypatch.setattr(vectorstore.VectorStore, "build", fail_if_rebuilt)
    loaded = vectorstore.get_vector_store()

    assert loaded.is_ready
    assert loaded.index.ntotal == original.index.ntotal


def test_vector_index_build_errors_are_reported(isolated_vector_store, monkeypatch):
    def fail_embedding(texts):
        raise RuntimeError("embedding service unavailable")

    monkeypatch.setattr(vectorstore, "embed_texts", fail_embedding)

    with pytest.raises(RuntimeError, match="embedding service unavailable"):
        vectorstore.get_vector_store()

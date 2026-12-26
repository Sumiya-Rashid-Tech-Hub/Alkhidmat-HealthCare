"""Persistent FAISS vector store over KB files + hybrid (BM25+semantic) search,
RRF fusion, cross-encoder reranking, and neighbor-chunk expansion."""
import json
import logging
import pickle
import re
from pathlib import Path

import faiss
import numpy as np

from ..core.config import get_settings
from .embeddings import embed_texts

logger = logging.getLogger(__name__)
settings = get_settings()
INDEX_DIR = Path(settings.data_path) / "vectorstore"
INDEX_FILE = INDEX_DIR / "index.faiss"
META_FILE = INDEX_DIR / "meta.pkl"

try:
    from rank_bm25 import BM25Okapi
    _HAS_BM25 = True
except Exception:
    _HAS_BM25 = False


def _words(text: str) -> list[str]:
    clean = "".join(ch.lower() if ch.isalnum() or ch == "-" else " " for ch in text)
    return clean.split()


class Chunk:
    def __init__(self, text: str, source: str, chunk_id: int, position: int = 0):
        self.text = text
        self.source = source
        self.id = chunk_id
        self.position = position  # ordinal within source file (for neighbor expansion)

    def to_dict(self):
        return {"text": self.text, "source": self.source, "id": self.id,
                "position": self.position}

    @staticmethod
    def from_dict(d):
        return Chunk(d["text"], d["source"], d["id"], d.get("position", 0))


class VectorStore:
    def __init__(self):
        INDEX_DIR.mkdir(parents=True, exist_ok=True)
        self.index = None
        self.chunks: list[Chunk] = []
        self._bm25 = None
        self._reranker = None
        self._load()

    def _load(self):
        if not INDEX_FILE.exists() and not META_FILE.exists():
            return
        if not INDEX_FILE.exists() or not META_FILE.exists():
            logger.warning("Vector index files are incomplete; rebuilding from the knowledge base.")
            return
        try:
            index = faiss.read_index(str(INDEX_FILE))
            with META_FILE.open("rb") as f:
                metadata = pickle.load(f)
            if not isinstance(metadata, list):
                raise ValueError("Vector index metadata is not a chunk list.")
            chunks = [Chunk.from_dict(item) for item in metadata]
            if index.ntotal == 0 or index.ntotal != len(chunks):
                raise ValueError("Vector index and metadata chunk counts do not match.")
        except (OSError, EOFError, pickle.UnpicklingError, RuntimeError,
                ValueError, TypeError, KeyError) as error:
            logger.warning("Vector index could not be loaded; rebuilding from the knowledge base: %s", error)
            return
        self.index = index
        self.chunks = chunks
        self._build_bm25()

    @property
    def is_ready(self) -> bool:
        return (self.index is not None and self.index.ntotal > 0
                and self.index.ntotal == len(self.chunks))

    def save(self):
        if not self.is_ready:
            raise RuntimeError("Cannot save an empty or inconsistent vector index.")
        faiss.write_index(self.index, str(INDEX_FILE))
        with META_FILE.open("wb") as f:
            pickle.dump([c.to_dict() for c in self.chunks], f)
        self._bm25 = None
        self._build_bm25()

    # ---------- indexing ----------

    @staticmethod
    def chunk_markdown(text: str, source: str, size: int = 900, overlap: int = 120) -> list[Chunk]:
        paras = [p.strip() for p in text.split("\n\n") if p.strip()]
        chunks, cur = [], ""
        for p in paras:
            if len(cur) + len(p) + 2 > size and cur:
                chunks.append(cur.strip())
                cur = cur[-overlap:] + "\n\n" + p if overlap else p
            else:
                cur = (cur + "\n\n" + p).strip()
        if cur.strip():
            chunks.append(cur.strip())
        # hard-wrap oversized chunks
        out = []
        for c in chunks:
            if len(c) <= size * 1.5:
                out.append(c)
            else:
                for i in range(0, len(c), size - overlap):
                    out.append(c[i:i + size])
        return [Chunk(t, source, i, i) for i, t in enumerate(out)]

    def build(self, kb_dir: Path | None = None):
        kb_dir = kb_dir or settings.kb_path
        self.chunks = []
        texts = []
        for f in sorted(kb_dir.glob("*.md")):
            content = f.read_text(encoding="utf-8")
            file_chunks = self.chunk_markdown(content, f.name)
            # position = ordinal among chunks of the same file
            for i, c in enumerate(file_chunks):
                c.id = len(self.chunks)
                c.position = i
                self.chunks.append(c)
                texts.append(c.text)
        if not texts:
            self.index = None
            raise RuntimeError(f"No Markdown files found to build the vector index in {kb_dir}.")
        embs = embed_texts(texts)
        dim = embs.shape[1]
        self.index = faiss.IndexFlatIP(dim)
        self.index.add(embs)
        self.save()
        return len(self.chunks)

    def add_texts(self, items: list[tuple[str, str]]):
        """items: list of (text, source). Appends to existing index."""
        if not items:
            return
        new_chunks, texts = [], []
        for text, source in items:
            for c in self.chunk_markdown(text, source):
                c.id = len(self.chunks) + len(new_chunks)
                c.position = sum(1 for x in self.chunks if x.source == source) + len(new_chunks)
                new_chunks.append(c)
                texts.append(c.text)
        embs = embed_texts(texts)
        if self.index is None:
            self.index = faiss.IndexFlatIP(embs.shape[1])
        self.index.add(embs)
        self.chunks.extend(new_chunks)
        self.save()

    # ---------- retrieval stages ----------

    def _build_bm25(self):
        if not _HAS_BM25 or not self.chunks:
            self._bm25 = None
            return
        try:
            self._bm25 = BM25Okapi([_words(c.text) for c in self.chunks])
        except Exception:
            self._bm25 = None

    def semantic_search(self, query: str, k: int = 10) -> list[dict]:
        if self.index is None or not self.chunks:
            return []
        q = embed_texts([query])[0].reshape(1, -1)
        k = min(k, self.index.ntotal)
        scores, ids = self.index.search(q, k)
        out = []
        for score, i in zip(scores[0], ids[0]):
            if 0 <= i < len(self.chunks):
                c = self.chunks[i]
                out.append({"chunk": c, "score": float(score)})
        return out

    def keyword_search(self, query: str, k: int = 10) -> list[dict]:
        if self._bm25 is None:
            return []
        try:
            scores = self._bm25.get_scores(_words(query))
        except Exception:
            return []
        order = np.argsort(-scores)[:k]
        return [{"chunk": self.chunks[i], "score": float(scores[i])}
                for i in order if 0 <= i < len(self.chunks)]

    @staticmethod
    def rrf_merge(lists: list[list[dict]], k: int = 60, limit: int = 10) -> list[dict]:
        """Reciprocal Rank Fusion of multiple ranked lists."""
        points, keep = {}, {}
        for results in lists:
            for rank, item in enumerate(results, start=1):
                cid = item["chunk"].id
                points[cid] = points.get(cid, 0) + 1 / (k + rank)
                keep[cid] = item
        order = sorted(points, key=points.get, reverse=True)[:limit]
        return [dict(keep[i], score=points[i]) for i in order]

    def hybrid_search(self, query: str, k: int = 10) -> list[dict]:
        return self.rrf_merge(
            [self.semantic_search(query, k=k), self.keyword_search(query, k=k)],
            limit=k)

    def _get_reranker(self):
        if self._reranker is None:
            try:
                from sentence_transformers import CrossEncoder
                self._reranker = CrossEncoder(settings.reranker_model)
            except Exception:
                self._reranker = False
        return self._reranker or None

    def rerank(self, question: str, found: list[dict], top_n: int = 5) -> list[dict]:
        """Cross-encoder rerank; disabled by default to avoid slow first calls."""
        if not found:
            return []
        if not getattr(settings, "use_reranker", False):
            return found[:top_n]
        r = self._get_reranker()
        if r is None:
            return found[:top_n]
        try:
            scores = r.predict([(question, p["chunk"].text) for p in found])
            ranked = sorted(zip(found, scores), key=lambda x: x[1], reverse=True)
            return [dict(p, score=float(s)) for p, s in ranked[:top_n]]
        except Exception:
            return found[:top_n]

    def add_neighbours(self, found: list[dict]) -> list[dict]:
        """Expand each hit with adjacent chunks from the same file (long-context)."""
        out, seen = [], set()
        by_file: dict[str, dict[int, Chunk]] = {}
        for c in self.chunks:
            by_file.setdefault(c.source, {})[c.position] = c
        for item in found:
            c = item["chunk"]
            for pos in (c.position, c.position + 1):
                nb = by_file.get(c.source, {}).get(pos)
                if nb and nb.id not in seen:
                    seen.add(nb.id)
                    out.append({"chunk": nb, "score": item.get("score", 0)})
        return out or found

    def smart_search(self, question: str, k: int = 10, top_n: int = 5,
                    use_rerank: bool = True, expand: bool = True) -> list[dict]:
        """Full advanced pipeline: hybrid -> rerank -> neighbor expansion."""
        hits = self.hybrid_search(question, k=k)
        if use_rerank:
            hits = self.rerank(question, hits, top_n=top_n * 2)
        else:
            hits = hits[:top_n * 2]
        if expand:
            hits = self.add_neighbours(hits)
        # dedupe preserving order, cap
        seen, out = set(), []
        for h in hits:
            cid = h["chunk"].id
            if cid not in seen:
                seen.add(cid)
                out.append(h)
            if len(out) >= top_n * 2:
                break
        return out[:top_n * 2]

    # backwards-compatible single-shot search used by older callers
    def search(self, query: str, k: int = 5) -> list[tuple[Chunk, float]]:
        hits = self.smart_search(query, k=k * 2, top_n=k)
        return [(h["chunk"], h.get("score", 0.0)) for h in hits[:k]]


_store: VectorStore | None = None


def get_vector_store() -> VectorStore:
    global _store
    if _store is None or not _store.is_ready:
        store = _store or VectorStore()
        if not store.is_ready:
            logger.info("Building missing vector index from the knowledge base.")
            store.build()
        if not store.is_ready:
            raise RuntimeError("Vector index build completed without producing a usable index.")
        _store = store
    return _store

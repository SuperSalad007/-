"""Мультиязычные эмбеддинги + локальная Chroma (с ленивой инициализацией)."""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
CHROMA_DIR = Path(__file__).resolve().parents[1] / "data" / "chroma"
COLLECTION_NAME = "paper_chunks"


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class EmbeddingIndex:
    def __init__(self) -> None:
        self._ready = False
        self._model: Any = None
        self._collection: Any = None
        self._error: str | None = None
        self._ccs_ids: list[str] = []
        self._ccs_vectors: list[list[float]] = []

    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def error(self) -> str | None:
        return self._error

    def _open_client(self):
        import chromadb
        from chromadb.config import Settings

        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(
            path=str(CHROMA_DIR),
            settings=Settings(anonymized_telemetry=False),
        )
        self._collection = client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
        return client

    def reset_storage(self) -> None:
        """Сброс повреждённого HNSW-индекса (после kill процесса и т.п.)."""
        import shutil

        self._ready = False
        self._collection = None
        if CHROMA_DIR.exists():
            shutil.rmtree(CHROMA_DIR, ignore_errors=True)
        logger.warning("Chroma storage reset at %s", CHROMA_DIR)

    def ensure(self) -> bool:
        if self._ready:
            return True
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(MODEL_NAME)
            try:
                self._open_client()
            except Exception as open_exc:  # noqa: BLE001
                logger.warning("Chroma open failed (%s), resetting storage", open_exc)
                self.reset_storage()
                self._open_client()
            self._ready = True
            logger.info("EmbeddingIndex ready: model=%s path=%s", MODEL_NAME, CHROMA_DIR)
            return True
        except Exception as exc:  # noqa: BLE001
            self._error = str(exc)
            logger.warning("EmbeddingIndex unavailable, Jaccard fallback: %s", exc)
            return False

    def encode(self, texts: list[str]) -> list[list[float]]:
        if not texts or not self.ensure() or self._model is None:
            return []
        return self._model.encode(texts, normalize_embeddings=True).tolist()

    def set_ccs_index(self, items: list[tuple[str, str]]) -> None:
        """items: [(ccs_id, text_for_embedding), ...]"""
        if not items or not self.ensure():
            self._ccs_ids = []
            self._ccs_vectors = []
            return
        self._ccs_ids = [i[0] for i in items]
        self._ccs_vectors = self.encode([i[1] for i in items])

    @property
    def ccs_ready(self) -> bool:
        return bool(self._ccs_ids) and self._ready

    def score_ccs(self, query_text: str, top_k: int = 3) -> list[tuple[str, float]]:
        if not self._ccs_ids or not self.ensure():
            return []
        qv = self.encode([query_text])
        if not qv:
            return []
        scored = [(_id, _cosine(qv[0], vec)) for _id, vec in zip(self._ccs_ids, self._ccs_vectors)]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def delete_paper(self, paper_id: str) -> None:
        if not self.ensure() or self._collection is None:
            return
        try:
            self._collection.delete(where={"paper_id": paper_id})
        except Exception:  # noqa: BLE001
            pass

    def upsert_chunks(self, chunks: list[dict]) -> None:
        if not chunks or not self.ensure() or self._collection is None or self._model is None:
            return
        ids = [c["id"] for c in chunks]
        texts = [c["text"] for c in chunks]
        metadatas = [
            {
                "paper_id": c["paper_id"],
                "chunk_type": c["chunk_type"],
                "ordinal": int(c.get("ordinal", 0)),
            }
            for c in chunks
        ]
        vectors = self.encode(texts)
        try:
            self._collection.upsert(ids=ids, embeddings=vectors, documents=texts, metadatas=metadatas)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Chroma upsert failed (%s), reset+retry", exc)
            self.reset_storage()
            if not self.ensure():
                return
            self._collection.upsert(ids=ids, embeddings=vectors, documents=texts, metadatas=metadatas)

    def count(self) -> int:
        if not self.ensure() or self._collection is None:
            return 0
        return int(self._collection.count())

    def query(self, text: str, n_results: int = 40) -> list[dict]:
        if not text.strip() or not self.ensure() or self._collection is None or self._model is None:
            return []
        count = self._collection.count()
        if count == 0:
            return []
        n = min(n_results, count)
        qvec = self.encode([text])
        raw = self._collection.query(
            query_embeddings=qvec,
            n_results=n,
            include=["metadatas", "distances"],
        )
        out: list[dict] = []
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]
        for meta, dist in zip(metas, dists):
            sim = 1.0 - float(dist)
            out.append(
                {
                    "paper_id": meta.get("paper_id"),
                    "chunk_type": meta.get("chunk_type", "body"),
                    "score": sim,
                }
            )
        return out


embedding_index = EmbeddingIndex()

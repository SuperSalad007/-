"""Мультиязычные эмбеддинги + локальная Chroma (с ленивой инициализацией)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
CHROMA_DIR = Path(__file__).resolve().parents[1] / "data" / "chroma"
COLLECTION_NAME = "paper_chunks"


class EmbeddingIndex:
    def __init__(self) -> None:
        self._ready = False
        self._model: Any = None
        self._collection: Any = None
        self._error: str | None = None

    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def error(self) -> str | None:
        return self._error

    def ensure(self) -> bool:
        if self._ready:
            return True
        try:
            from sentence_transformers import SentenceTransformer
            import chromadb
            from chromadb.config import Settings

            CHROMA_DIR.mkdir(parents=True, exist_ok=True)
            self._model = SentenceTransformer(MODEL_NAME)
            client = chromadb.PersistentClient(
                path=str(CHROMA_DIR),
                settings=Settings(anonymized_telemetry=False),
            )
            self._collection = client.get_or_create_collection(
                name=COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )
            self._ready = True
            logger.info("EmbeddingIndex ready: model=%s path=%s", MODEL_NAME, CHROMA_DIR)
            return True
        except Exception as exc:  # noqa: BLE001 — fallback to Jaccard
            self._error = str(exc)
            logger.warning("EmbeddingIndex unavailable, Jaccard fallback: %s", exc)
            return False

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
        vectors = self._model.encode(texts, normalize_embeddings=True).tolist()
        self._collection.upsert(ids=ids, embeddings=vectors, documents=texts, metadatas=metadatas)

    def count(self) -> int:
        if not self.ensure() or self._collection is None:
            return 0
        return int(self._collection.count())

    def query(self, text: str, n_results: int = 40) -> list[dict]:
        """Возвращает [{paper_id, chunk_type, score}] где score — cosine similarity 0..1."""
        if not text.strip() or not self.ensure() or self._collection is None or self._model is None:
            return []
        count = self._collection.count()
        if count == 0:
            return []
        n = min(n_results, count)
        qvec = self._model.encode([text], normalize_embeddings=True).tolist()
        raw = self._collection.query(
            query_embeddings=qvec,
            n_results=n,
            include=["metadatas", "distances"],
        )
        out: list[dict] = []
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]
        for meta, dist in zip(metas, dists):
            # cosine distance → similarity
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

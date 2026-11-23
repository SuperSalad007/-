"""Разбиение текста на чанки (каркас без токенизатора модели)."""

from __future__ import annotations


def chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    """Грубая нарезка по символам — замена токенного чанкера на этапе каркаса."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(0, end - overlap)
    return [c for c in chunks if c]


def build_chunks_for_paper(paper_id: str, title: str, abstract: str, fulltext: str | None) -> list[dict]:
    """Уровень 1: title+abstract; уровень 2: body-чанки full text."""
    items: list[dict] = []
    abstract_chunk = f"{title.strip()}\n\n{abstract.strip()}".strip()
    items.append(
        {
            "id": f"{paper_id}::abstract::0",
            "paper_id": paper_id,
            "text": abstract_chunk,
            "chunk_type": "abstract",
            "ordinal": 0,
        }
    )
    body_parts = chunk_text(fulltext or "")
    for i, part in enumerate(body_parts, start=1):
        items.append(
            {
                "id": f"{paper_id}::body::{i}",
                "paper_id": paper_id,
                "text": part,
                "chunk_type": "body",
                "ordinal": i,
            }
        )
    return items

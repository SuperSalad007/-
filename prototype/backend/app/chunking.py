"""Двухуровневый чанкинг: title+abstract и тело (~512 tok / overlap ~64)."""

from __future__ import annotations

import re

# MiniLM ~4 символа/токен; ориентир из ВКР: 512 / 64 токена
MAX_CHARS = 2000
OVERLAP_CHARS = 250


def chunk_text(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + max_chars, n)
        if end < n:
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind(". "), window.rfind(".\n"))
            if cut > max_chars // 3:
                end = start + cut + 1
        part = text[start:end].strip()
        if part:
            chunks.append(part)
        if end >= n:
            break
        start = max(0, end - overlap)
    return chunks


def _section_boost_parts(fulltext: str) -> list[str]:
    """Эвристика: introduction / conclusion / method в приоритетные чанки."""
    if not fulltext:
        return []
    lowered = fulltext.lower()
    markers = (
        "introduction",
        "conclusion",
        "related work",
        "method",
        "methodology",
        "введение",
        "заключение",
        "методы",
    )
    hits: list[tuple[int, str]] = []
    for m in markers:
        idx = lowered.find(m)
        if idx >= 0:
            snippet = fulltext[idx : idx + MAX_CHARS].strip()
            if len(snippet) > 120:
                hits.append((idx, snippet))
    hits.sort(key=lambda x: x[0])
    out: list[str] = []
    seen: set[str] = set()
    for _, snip in hits[:4]:
        key = snip[:80]
        if key in seen:
            continue
        seen.add(key)
        out.append(snip)
    return out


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

    body = (fulltext or "").strip()
    if body and abstract.strip():
        abs_head = abstract.strip()[:200]
        if abs_head and (body.startswith(abs_head) or abs_head in body[:800]):
            body = re.sub(re.escape(abs_head), " ", body, count=1, flags=re.IGNORECASE)

    priority = _section_boost_parts(body)
    rest = [p for p in chunk_text(body) if all(p[:60] != pr[:60] for pr in priority)]
    body_parts = (priority + rest)[:40]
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

from __future__ import annotations

import re
from datetime import datetime

import httpx

from ..models import Paper
from .base import OAConnector, YearPage

API_SEARCH = "https://cyberleninka.ru/api/search"
USER_AGENT = "OA-Source-Finder/0.2 (diploma; respectful crawl)"
# Поиск КиберЛенинки требует текст и не отдаёт каталог года.
CYBERLENINKA_WINDOW = 1000
API_WINDOW_NOTE = "исчерпано по лимиту API"


def _strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


def _papers_from_articles(items: list) -> list[Paper]:
    papers: list[Paper] = []
    for item in items:
        link = item.get("link") or ""
        if not link:
            continue
        if not link.startswith("http"):
            link = "https://cyberleninka.ru" + link
        title = _strip_tags(item.get("name") or "")
        abstract = _strip_tags(item.get("annotation") or "")
        ocr_parts = [_strip_tags(x) for x in (item.get("ocr") or []) if x]
        body_hint = "\n\n".join(ocr_parts)
        year = item.get("year") or datetime.now().year
        try:
            year = int(year)
        except (TypeError, ValueError):
            year = datetime.now().year
        authors = list(item.get("authors") or [])
        slug = link.rstrip("/").split("/")[-1]
        pdf_url = link.rstrip("/") + "/pdf"
        papers.append(
            Paper(
                id=f"cyberleninka:{slug}",
                title=title or slug,
                abstract=abstract or title,
                authors=authors,
                year=year,
                doi=None,
                url_oa=pdf_url,
                source="cyberleninka",
                external_id=slug,
                language="ru",
                is_oa=True,
                ccs_labels=[],
                fulltext=body_hint if len(body_hint) > 80 else None,
            )
        )
    return papers


class CyberleninkaConnector(OAConnector):
    """
    КиберЛенинка (RU OA) через публичный JSON API /api/search.
    Fulltext: PDF по URL .../pdf при наличии; иначе OCR-фрагменты + аннотация.
    """

    name = "cyberleninka"

    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        limit = max(1, min(int(limit), 20))
        payload = {"mode": "articles", "q": query, "size": limit, "from": 0}
        with httpx.Client(
            timeout=40.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            resp = client.post(API_SEARCH, json=payload)
            resp.raise_for_status()
            data = resp.json()

        return self.filter_oa(_papers_from_articles(data.get("articles") or []))

    def fetch_year(self, year: int, cursor: str | None = None, page_size: int = 20) -> YearPage:
        offset = int(cursor or "0")
        if offset >= CYBERLENINKA_WINDOW:
            return YearPage(
                papers=[],
                next_cursor=None,
                resume_cursor=str(offset),
                exhausted_note=API_WINDOW_NOTE,
            )
        size = max(1, min(int(page_size), 20, CYBERLENINKA_WINDOW - offset))
        payload = {"mode": "articles", "q": "и", "size": size, "from": offset}
        with httpx.Client(
            timeout=40.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            resp = client.post(API_SEARCH, json=payload)
            resp.raise_for_status()
            data = resp.json()

        raw = data.get("articles") or []
        papers = [p for p in self.filter_oa(_papers_from_articles(raw)) if p.year == year]
        found = data.get("found")
        total_n = int(found) if isinstance(found, int) else None
        next_offset = offset + size
        hit_window = next_offset >= CYBERLENINKA_WINDOW and (total_n is None or total_n > CYBERLENINKA_WINDOW)
        reached_end = not raw or (total_n is not None and next_offset >= total_n)
        if hit_window or (next_offset >= CYBERLENINKA_WINDOW and not reached_end):
            return YearPage(
                papers=papers,
                next_cursor=None,
                resume_cursor=str(min(next_offset, CYBERLENINKA_WINDOW)),
                total=total_n,
                exhausted_note=API_WINDOW_NOTE,
            )
        if reached_end:
            return YearPage(
                papers=papers,
                next_cursor=None,
                resume_cursor=str(next_offset),
                total=total_n,
            )
        return YearPage(
            papers=papers,
            next_cursor=str(next_offset),
            resume_cursor=str(next_offset),
            total=total_n,
        )

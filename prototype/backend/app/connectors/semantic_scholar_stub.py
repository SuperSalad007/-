from __future__ import annotations

import logging
import time
from datetime import datetime

import httpx

from ..models import Paper
from .base import OAConnector, YearPage

S2_API = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,abstract,year,authors,externalIds,openAccessPdf,isOpenAccess"
# Поиск S2 отдаёт не каталог года, а окно релевантности.
S2_WINDOW = 1000
API_WINDOW_NOTE = "исчерпано по лимиту API"
log = logging.getLogger(__name__)


def _papers_from_s2(items: list) -> list[Paper]:
    papers: list[Paper] = []
    for item in items:
        pdf = item.get("openAccessPdf") or {}
        pdf_url = (pdf.get("url") or "").strip()
        if not pdf_url:
            continue
        pid = item.get("paperId") or f"s2-{len(papers)}"
        authors = [a.get("name") for a in (item.get("authors") or []) if a.get("name")]
        year = item.get("year") or datetime.now().year
        ext = item.get("externalIds") or {}
        doi = ext.get("DOI")
        papers.append(
            Paper(
                id=f"s2:{pid}",
                title=item.get("title") or pid,
                abstract=(item.get("abstract") or item.get("title") or ""),
                authors=authors,
                year=int(year),
                doi=doi,
                url_oa=pdf_url,
                source="semantic_scholar",
                external_id=pid,
                language="en",
                is_oa=True,
                ccs_labels=[],
                fulltext=None,
            )
        )
    return papers


class SemanticScholarConnector(OAConnector):
    name = "semantic_scholar"

    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        limit = max(1, min(int(limit), 50))
        params = {
            "query": query,
            "limit": limit,
            "fields": S2_FIELDS,
        }
        headers = {"User-Agent": "OA-Source-Finder/0.2"}
        # без ключа S2 часто отдаёт 429/5xx — retry, иначе пустой список (не валим весь multi-ingest)
        with httpx.Client(timeout=40.0, follow_redirects=True) as client:
            resp = client.get(S2_API, params=params, headers=headers)
            if resp.status_code in {429, 500, 502, 503}:
                time.sleep(2.0)
                resp = client.get(S2_API, params=params, headers=headers)
            if resp.status_code >= 400:
                log.warning("Semantic Scholar HTTP %s: %s", resp.status_code, resp.text[:200])
                return []
            data = resp.json()

        return self.filter_oa(_papers_from_s2(data.get("data") or []))

    def fetch_year(self, year: int, cursor: str | None = None, page_size: int = 100) -> YearPage:
        offset = int(cursor or "0")
        if offset >= S2_WINDOW:
            return YearPage(
                papers=[],
                next_cursor=None,
                resume_cursor=str(offset),
                total=None,
                exhausted_note=API_WINDOW_NOTE,
            )
        limit = max(1, min(int(page_size), 100, S2_WINDOW - offset))
        params = {
            "query": "the",
            "year": f"{int(year)}-{int(year)}",
            "offset": offset,
            "limit": limit,
            "fields": S2_FIELDS,
        }
        headers = {"User-Agent": "OA-Source-Finder/0.2"}
        with httpx.Client(timeout=40.0, follow_redirects=True) as client:
            resp = client.get(S2_API, params=params, headers=headers)
            if resp.status_code in {429, 500, 502, 503}:
                time.sleep(2.0)
                resp = client.get(S2_API, params=params, headers=headers)
            if resp.status_code >= 400:
                log.warning("Semantic Scholar HTTP %s: %s", resp.status_code, resp.text[:200])
                resp.raise_for_status()
            data = resp.json()

        raw = data.get("data") or []
        papers = [p for p in self.filter_oa(_papers_from_s2(raw)) if p.year == year]
        total = data.get("total")
        total_n = int(total) if isinstance(total, int) else None
        next_offset = offset + limit
        hit_window = next_offset >= S2_WINDOW and (total_n is None or total_n > S2_WINDOW)
        reached_end = not raw or (total_n is not None and next_offset >= total_n)
        if hit_window or (next_offset >= S2_WINDOW and not reached_end):
            return YearPage(
                papers=papers,
                next_cursor=None,
                resume_cursor=str(min(next_offset, S2_WINDOW)),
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

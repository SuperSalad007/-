from __future__ import annotations

from datetime import datetime

import httpx

from ..models import Paper
from .base import OAConnector, YearPage

OPENALEX_API = "https://api.openalex.org/works"


def _year_from(item: dict) -> int:
    y = item.get("publication_year")
    if isinstance(y, int) and y > 1900:
        return y
    return datetime.now().year


def _oa_url(item: dict) -> str:
    """Предпочитаем прямой PDF, затем любой OA URL."""
    best = item.get("best_oa_location") if isinstance(item.get("best_oa_location"), dict) else {}
    if best.get("pdf_url"):
        return best["pdf_url"]
    oa = item.get("open_access") or {}
    if oa.get("oa_url"):
        return oa["oa_url"]
    primary = item.get("primary_location") if isinstance(item.get("primary_location"), dict) else {}
    if primary.get("pdf_url"):
        return primary["pdf_url"]
    return best.get("landing_page_url") or primary.get("landing_page_url") or ""


def _abstract_from_inverted(inv: dict | None) -> str:
    if not inv:
        return ""
    # OpenAlex inverted index → reconstruct roughly
    positions: list[tuple[int, str]] = []
    for word, idxs in inv.items():
        for i in idxs:
            positions.append((i, word))
    positions.sort(key=lambda x: x[0])
    return " ".join(w for _, w in positions)


def _split_since_cursor(cursor: str | None) -> tuple[str | None, str]:
    """Курсор `since:YYYY-MM-DD` или `since:YYYY-MM-DD|<openalex cursor>`."""
    if not cursor:
        return None, "*"
    if cursor.startswith("since:"):
        rest = cursor[len("since:") :]
        if "|" in rest:
            since, oa_cursor = rest.split("|", 1)
            return since or None, oa_cursor or "*"
        return rest or None, "*"
    return None, cursor


def _paper_from_work(item: dict, fallback_id: str) -> tuple[int, Paper] | None:
    oa_url = _oa_url(item)
    if not oa_url:
        return None
    best = item.get("best_oa_location") if isinstance(item.get("best_oa_location"), dict) else {}
    has_pdf = 1 if (best.get("pdf_url") or ".pdf" in oa_url.lower()) else 0
    oid = (item.get("id") or "").rstrip("/").split("/")[-1] or fallback_id
    title = item.get("display_name") or oid
    abstract = _abstract_from_inverted(item.get("abstract_inverted_index"))
    authors = []
    for author in item.get("authorships") or []:
        name = ((author.get("author") or {}).get("display_name")) or ""
        if name:
            authors.append(name)
    doi = None
    raw_doi = item.get("doi") or ""
    if raw_doi:
        doi = raw_doi.replace("https://doi.org/", "").strip()
    paper = Paper(
        id=f"openalex:{oid}",
        title=title,
        abstract=abstract or title,
        authors=authors,
        year=_year_from(item),
        doi=doi,
        url_oa=oa_url,
        source="openalex",
        external_id=oid,
        language="en",
        is_oa=True,
        ccs_labels=[],
        fulltext=None,
    )
    return has_pdf, paper


def _papers_from_results(results: list) -> list[Paper]:
    papers: list[Paper] = []
    for item in results:
        built = _paper_from_work(item, f"oa-{len(papers)}")
        if built:
            papers.append(built[1])
    return papers


class OpenAlexConnector(OAConnector):
    name = "openalex"

    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        limit = max(1, min(int(limit), 50))
        # берём с запасом и оставляем записи с OA URL (лучше с pdf_url)
        params = {
            "search": query,
            "filter": "is_oa:true,has_oa:true",
            "per_page": min(50, max(limit * 3, limit)),
            "mailto": "oa-source-finder@local",
        }
        with httpx.Client(timeout=40.0, follow_redirects=True) as client:
            resp = client.get(
                OPENALEX_API,
                params=params,
                headers={"User-Agent": "OA-Source-Finder/0.2"},
            )
            resp.raise_for_status()
            data = resp.json()

        ranked: list[tuple[int, Paper]] = []
        for item in data.get("results") or []:
            built = _paper_from_work(item, f"oa-{len(ranked)}")
            if built:
                ranked.append(built)
        ranked.sort(key=lambda x: x[0], reverse=True)
        papers = [p for _, p in ranked[:limit]]
        return self.filter_oa(papers)

    def fetch_year(self, year: int, cursor: str | None = None, page_size: int = 25) -> YearPage:
        since, oa_cursor = _split_since_cursor(cursor)
        page_size = max(1, min(int(page_size), 50))
        filt = f"publication_year:{int(year)},is_oa:true"
        if since:
            filt += f",from_created_date:{since}"
        params = {
            "filter": filt,
            "per_page": page_size,
            "cursor": oa_cursor,
            "mailto": "oa-source-finder@local",
        }
        with httpx.Client(timeout=40.0, follow_redirects=True) as client:
            resp = client.get(
                OPENALEX_API,
                params=params,
                headers={"User-Agent": "OA-Source-Finder/0.2"},
            )
            resp.raise_for_status()
            data = resp.json()

        papers = _papers_from_results(data.get("results") or [])
        papers = [p for p in self.filter_oa(papers) if p.year == year]
        meta = data.get("meta") or {}
        total = meta.get("count")
        total_n = int(total) if isinstance(total, int) else None
        next_oa = meta.get("next_cursor") or None
        raw = data.get("results") or []
        if not raw or not next_oa:
            return YearPage(papers=papers, next_cursor=None, resume_cursor=cursor or "*", total=total_n)
        resume = f"since:{since}|{next_oa}" if since else str(next_oa)
        return YearPage(papers=papers, next_cursor=resume, resume_cursor=resume, total=total_n)

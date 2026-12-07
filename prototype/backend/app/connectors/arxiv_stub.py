from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime

import httpx

from ..models import Paper
from .base import OAConnector, YearPage

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
OPENSEARCH_NS = {"opensearch": "http://a9.com/-/spec/opensearch/1.1/"}
ARXIV_API = "https://export.arxiv.org/api/query"


def _text(el: ET.Element | None) -> str:
    if el is None or el.text is None:
        return ""
    return re.sub(r"\s+", " ", el.text).strip()


def _year_from_published(published: str) -> int:
    if not published:
        return datetime.now().year
    try:
        return int(published[:4])
    except ValueError:
        return datetime.now().year


def _arxiv_id(entry: ET.Element) -> str:
    raw = _text(entry.find("atom:id", ATOM_NS))
    # http://arxiv.org/abs/2301.12345v1 → 2301.12345
    m = re.search(r"arxiv\.org/abs/([^/\s]+)", raw)
    if m:
        return re.sub(r"v\d+$", "", m.group(1))
    return raw.rsplit("/", 1)[-1]


def _paper_from_entry(entry: ET.Element) -> Paper:
    aid = _arxiv_id(entry)
    title = _text(entry.find("atom:title", ATOM_NS))
    abstract = _text(entry.find("atom:summary", ATOM_NS))
    published = _text(entry.find("atom:published", ATOM_NS))
    authors = [
        _text(a.find("atom:name", ATOM_NS))
        for a in entry.findall("atom:author", ATOM_NS)
        if _text(a.find("atom:name", ATOM_NS))
    ]
    pdf_url = ""
    for link in entry.findall("atom:link", ATOM_NS):
        if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
            pdf_url = link.attrib.get("href", "")
            break
    if not pdf_url:
        pdf_url = f"https://arxiv.org/pdf/{aid}.pdf"

    doi = None
    doi_el = entry.find("arxiv:doi", ATOM_NS)
    if doi_el is not None and doi_el.text:
        doi = doi_el.text.strip()

    return Paper(
        id=f"arxiv:{aid}",
        title=title or aid,
        abstract=abstract,
        authors=authors,
        year=_year_from_published(published),
        doi=doi,
        url_oa=pdf_url,
        source="arxiv",
        external_id=aid,
        language="en",
        is_oa=True,
        ccs_labels=[],
        fulltext=None,
    )


def parse_arxiv_feed(xml_text: str, start: int) -> tuple[list[Paper], int | None, str | None]:
    """Возвращает статьи, totalResults и курсор следующей страницы (None — конец)."""
    root = ET.fromstring(xml_text)
    total_el = root.find("opensearch:totalResults", OPENSEARCH_NS)
    total: int | None = None
    if total_el is not None and total_el.text and total_el.text.strip().isdigit():
        total = int(total_el.text.strip())
    entries = root.findall("atom:entry", ATOM_NS)
    papers = [_paper_from_entry(entry) for entry in entries]
    next_start = start + len(entries)
    if not entries or (total is not None and next_start >= total):
        return papers, total, None
    return papers, total, str(next_start)


class ArxivConnector(OAConnector):
    name = "arxiv"

    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        limit = max(1, min(int(limit), 50))
        params = {
            "search_query": f"all:{query}",
            "start": 0,
            "max_results": limit,
            "sortBy": "relevance",
            "sortOrder": "descending",
        }
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            resp = client.get(ARXIV_API, params=params, headers={"User-Agent": "OA-Source-Finder/0.1"})
            resp.raise_for_status()
        papers, _, _ = parse_arxiv_feed(resp.text, 0)
        return self.filter_oa(papers)

    def fetch_year(self, year: int, cursor: str | None = None, page_size: int = 50) -> YearPage:
        start = int(cursor or "0")
        page_size = max(1, min(int(page_size), 100))
        params = {
            "search_query": f"submittedDate:[{year}01010000 TO {year}12312359]",
            "start": start,
            "max_results": page_size,
            "sortBy": "submittedDate",
            "sortOrder": "ascending",
        }
        with httpx.Client(timeout=40.0, follow_redirects=True) as client:
            resp = client.get(ARXIV_API, params=params, headers={"User-Agent": "OA-Source-Finder/0.2"})
            resp.raise_for_status()
        papers, total, next_cursor = parse_arxiv_feed(resp.text, start)
        papers = [p for p in self.filter_oa(papers) if p.year == year]
        if next_cursor is None:
            resume = str(total) if total is not None else str(start)
        else:
            resume = next_cursor
        return YearPage(
            papers=papers,
            next_cursor=next_cursor,
            resume_cursor=resume,
            total=total,
        )

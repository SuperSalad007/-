"""Общий пайплайн: metadata → PDF fulltext → upsert в store."""

from __future__ import annotations

import logging
import time

from .models import Paper
from .pdf_extract import extract_fulltext_from_url
from .store import store

logger = logging.getLogger(__name__)


def enrich_fulltext(paper: Paper, *, delay_s: float = 0.0) -> bool:
    if paper.fulltext and len(paper.fulltext) > 80:
        return True
    if delay_s > 0:
        time.sleep(delay_s)
    text = extract_fulltext_from_url(paper.url_oa, cache_key=paper.id)
    if text:
        paper.fulltext = text
        return True
    return False


def _has_fulltext(paper: Paper) -> bool:
    return bool(paper.fulltext and len(paper.fulltext) > 80)


def ingest_papers(
    papers: list[Paper],
    *,
    fetch_pdf: bool = True,
    pdf_delay_s: float = 1.0,
) -> dict:
    accepted = 0
    new = 0
    with_fulltext = 0
    chunks_total = 0
    paper_ids: list[str] = []
    skipped = 0
    downloaded = False

    for paper in papers:
        dup_id = store.find_duplicate_id(paper)
        existing = store.papers.get(dup_id) if dup_id else None
        if existing and _has_fulltext(existing):
            skipped += 1
            continue
        if fetch_pdf:
            ok = enrich_fulltext(paper, delay_s=pdf_delay_s if downloaded else 0.0)
            downloaded = True
            if ok:
                with_fulltext += 1
        try:
            n = store.upsert_paper(paper)
        except ValueError:
            continue
        accepted += 1
        chunks_total += n
        paper_ids.append(paper.id)
        if existing is None:
            new += 1

    return {
        "fetched": len(papers),
        "accepted": accepted,
        "new": new,
        "skipped": skipped,
        "skipped_dup": skipped,
        "with_fulltext": with_fulltext,
        "chunks_created": chunks_total,
        "paper_ids": paper_ids,
        "papers_total": len(store.papers),
        "corpus_fulltext": store.with_fulltext,
    }

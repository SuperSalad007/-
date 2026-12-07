"""Фоновый обход OA-статей по году счётчика."""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta

from .connectors import (
    ArxivConnector,
    CyberleninkaConnector,
    OpenAlexConnector,
    SemanticScholarConnector,
)
from .crawl_schedule import (
    SOURCE_LABELS,
    SOURCE_TO_UI,
    START_YEAR,
    normalize_sources,
    rescan_cursor,
    seconds_until_run,
    year_is_complete,
)
from .ingest_pipeline import ingest_papers
from . import persistence

logger = logging.getLogger(__name__)

CONNECTORS = {
    "arxiv": ArxivConnector,
    "openalex": OpenAlexConnector,
    "semantic_scholar": SemanticScholarConnector,
    "cyberleninka": CyberleninkaConnector,
}
PAGE_SIZE = {
    "arxiv": 10,
    "openalex": 10,
    "semantic_scholar": 100,
    "cyberleninka": 20,
}
PAGE_DELAY_S = {
    "arxiv": 3.0,
    "openalex": 0.2,
    "semantic_scholar": 1.0,
    "cyberleninka": 1.0,
}
MAX_PAGE_ERRORS = 3


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def set_crawl_sources(names: list[str]) -> list[str]:
    canonical = normalize_sources(names)
    persistence.set_sources(canonical)
    return [SOURCE_TO_UI[s] for s in canonical]


def crawl_status() -> dict:
    year = persistence.get_crawl_year()
    year_now = date.today().year
    sources = persistence.get_sources()
    by_source = []
    statuses: list[str] = []
    for source in sources:
        row = persistence.get_progress(year, source)
        status = (row or {}).get("status") or "running"
        statuses.append(status)
        by_source.append(
            {
                "source": SOURCE_TO_UI.get(source, source),
                "label": SOURCE_LABELS.get(source, source),
                "status": status,
                "new": int((row or {}).get("new_count") or 0),
                "skipped": int((row or {}).get("skipped_count") or 0),
                "total": (row or {}).get("total"),
                "note": (row or {}).get("note") or "",
                "error": (row or {}).get("error") or "",
            }
        )
    run_status = persistence.get_run_status()
    if run_status == "running":
        phase = "running"
    elif year_is_complete(statuses) and year >= year_now:
        phase = "closed"
    else:
        phase = "waiting"
    wait = seconds_until_run(datetime.now(), persistence.get_last_run_date())
    next_run_at = None
    if phase != "running":
        next_run_at = (datetime.now() + timedelta(seconds=wait)).isoformat(timespec="minutes")
    return {
        "year": year,
        "year_now": year_now,
        "phase": phase,
        "run_status": run_status,
        "sources": [SOURCE_TO_UI.get(s, s) for s in sources],
        "by_source": by_source,
        "next_run_at": next_run_at,
    }


class CrawlWorker:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._retries: dict[tuple[int, str], int] = {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="year-crawl", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            wait = seconds_until_run(datetime.now(), persistence.get_last_run_date())
            persistence.set_run_status("waiting" if wait > 0 else "running")
            if wait > 0:
                if self._stop.wait(min(wait, 30)):
                    return
                continue
            self._execute_run()

    def _execute_run(self) -> None:
        finished = False
        persistence.set_run_status("running")
        try:
            self._rescan_closed_years()
            while not self._stop.is_set():
                if not persistence.get_sources():
                    persistence.set_run_status("waiting")
                    if self._stop.wait(5):
                        return
                    persistence.set_run_status("running")
                    continue
                year = persistence.get_crawl_year()
                year_now = date.today().year
                if year > year_now:
                    persistence.set_crawl_year(year_now)
                    year = year_now
                self._ensure_sources(year)
                if self._year_finished(year):
                    if year < year_now:
                        persistence.set_crawl_year(year + 1)
                        self._ensure_sources(year + 1)
                        logger.info("Счётчик года: %s", year + 1)
                        continue
                    finished = True
                    break
                moved = False
                for source in persistence.get_sources():
                    if self._stop.is_set():
                        return
                    row = persistence.ensure_progress(year, source)
                    if row.get("status") in {"done", "error"}:
                        continue
                    self._one_page(year, source)
                    moved = True
                if not moved:
                    time.sleep(1)
        finally:
            if finished and not self._stop.is_set():
                persistence.set_last_run_date(date.today())
            persistence.set_run_status("waiting")

    def _rescan_closed_years(self) -> None:
        current = persistence.get_crawl_year()
        for year in range(START_YEAR, current):
            if self._stop.is_set():
                return
            self._reopen_finished(year)
            self._drain_year(year)
        self._reopen_finished(current)

    def _reopen_finished(self, year: int) -> None:
        for source in persistence.get_sources():
            row = persistence.ensure_progress(year, source)
            status = row.get("status")
            if status == "done":
                persistence.update_progress(
                    year,
                    source,
                    status="running",
                    cursor=rescan_cursor(source, row.get("cursor") or "", row.get("last_scan_at") or ""),
                    error="",
                    updated_at=_now_iso(),
                )
                self._retries.pop((year, source), None)
            elif status == "error":
                persistence.update_progress(year, source, status="running", error="", updated_at=_now_iso())
                self._retries.pop((year, source), None)

    def _drain_year(self, year: int) -> None:
        while not self._stop.is_set() and not self._year_finished(year):
            for source in persistence.get_sources():
                if self._stop.is_set():
                    return
                row = persistence.ensure_progress(year, source)
                if row.get("status") in {"done", "error"}:
                    continue
                self._one_page(year, source)

    def _ensure_sources(self, year: int) -> None:
        for source in persistence.get_sources():
            persistence.ensure_progress(year, source)

    def _year_finished(self, year: int) -> bool:
        sources = persistence.get_sources()
        statuses = []
        for source in sources:
            row = persistence.get_progress(year, source) or persistence.ensure_progress(year, source)
            statuses.append(str(row.get("status") or "running"))
        return year_is_complete(statuses)

    def _one_page(self, year: int, source: str) -> None:
        row = persistence.ensure_progress(year, source)
        connector_cls = CONNECTORS.get(source)
        if connector_cls is None:
            persistence.update_progress(
                year,
                source,
                status="error",
                error="неизвестный источник",
                updated_at=_now_iso(),
            )
            return
        try:
            page = connector_cls().fetch_year(
                year,
                cursor=row.get("cursor") or None,
                page_size=PAGE_SIZE.get(source, 25),
            )
            stats = ingest_papers(page.papers, fetch_pdf=True, pdf_delay_s=1.0)
        except Exception as exc:
            attempt = self._retries.get((year, source), 0) + 1
            self._retries[(year, source)] = attempt
            logger.warning("Обход %s %s: %s", source, year, exc)
            persistence.update_progress(
                year,
                source,
                status="error" if attempt >= MAX_PAGE_ERRORS else "running",
                error=str(exc)[:300],
                updated_at=_now_iso(),
            )
            time.sleep(2)
            return

        self._retries.pop((year, source), None)
        done = page.next_cursor is None
        total = page.total if page.total is not None else row.get("total")
        persistence.update_progress(
            year,
            source,
            cursor=page.resume_cursor or "",
            status="done" if done else "running",
            new_count=int(row.get("new_count") or 0) + int(stats.get("new") or 0),
            skipped_count=int(row.get("skipped_count") or 0) + int(stats.get("skipped") or 0),
            total=total,
            note=(page.exhausted_note or "") if done else (row.get("note") or ""),
            error="",
            updated_at=_now_iso(),
            last_scan_at=date.today().isoformat() if done else (row.get("last_scan_at") or ""),
        )
        delay = PAGE_DELAY_S.get(source, 1.0)
        if delay > 0 and not self._stop.is_set():
            self._stop.wait(delay)


worker = CrawlWorker()

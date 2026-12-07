"""Обход по году: расписание, курсор в SQLite, пропуск уже скачанных, счётчик."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

os.environ["OA_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "crawl.sqlite3")

import app.embeddings as embeddings  # noqa: E402

embeddings.embedding_index.ensure = lambda *args, **kwargs: False  # type: ignore[method-assign]
embeddings.embedding_index.upsert_chunks = lambda *args, **kwargs: None  # type: ignore[method-assign]
embeddings.embedding_index.delete_paper = lambda *args, **kwargs: None  # type: ignore[method-assign]

from app.connectors.arxiv_stub import parse_arxiv_feed  # noqa: E402
from app.connectors.base import YearPage  # noqa: E402
from app.crawl import CrawlWorker, crawl_status  # noqa: E402
from app.crawl_schedule import rescan_cursor, seconds_until_run, year_is_complete  # noqa: E402
from app.ingest_pipeline import ingest_papers  # noqa: E402
from app.models import Paper  # noqa: E402
from app import persistence  # noqa: E402
from app.store import store  # noqa: E402


def _paper(pid: str, **kwargs) -> Paper:
    data = dict(
        id=pid,
        title=f"Title {pid}",
        abstract="abstract text",
        year=2010,
        doi=None,
        url_oa=f"https://example.org/{pid}.pdf",
        source="arxiv",
        external_id=pid,
        is_oa=True,
        fulltext=None,
    )
    data.update(kwargs)
    return Paper(**data)


class ScheduleTests(unittest.TestCase):
    def test_before_slot_waits(self) -> None:
        now = datetime(2026, 6, 1, 1, 30)
        self.assertGreater(seconds_until_run(now, None), 0)

    def test_missed_slot_starts_now(self) -> None:
        now = datetime(2026, 6, 1, 15, 0)
        self.assertEqual(seconds_until_run(now, date(2026, 5, 31)), 0)

    def test_completed_today_waits_until_tomorrow(self) -> None:
        now = datetime(2026, 6, 1, 15, 0)
        self.assertGreater(seconds_until_run(now, date(2026, 6, 1)), 0)

    def test_year_complete_requires_every_source(self) -> None:
        self.assertFalse(year_is_complete([]))
        self.assertFalse(year_is_complete(["done", "running"]))
        self.assertTrue(year_is_complete(["done", "error"]))

    def test_rescan_cursor(self) -> None:
        self.assertEqual(rescan_cursor("arxiv", "120", "2026-01-01"), "120")
        self.assertEqual(rescan_cursor("openalex", "*", "2026-03-02T00:00:00"), "since:2026-03-02")
        self.assertEqual(rescan_cursor("semantic_scholar", "1000", "2026-01-01"), "0")
        self.assertEqual(rescan_cursor("cyberleninka", "40", None), "0")


class ArxivFeedTests(unittest.TestCase):
    def test_parse_page_and_end(self) -> None:
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <opensearch:totalResults>2</opensearch:totalResults>
          <entry>
            <id>http://arxiv.org/abs/1001.00001v1</id>
            <title>One</title>
            <summary>Abstract one</summary>
            <published>2010-01-02T00:00:00Z</published>
            <author><name>A</name></author>
            <link title="pdf" href="https://arxiv.org/pdf/1001.00001" type="application/pdf"/>
          </entry>
        </feed>
        """
        papers, total, nxt = parse_arxiv_feed(xml, 0)
        self.assertEqual(total, 2)
        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0].external_id, "1001.00001")
        self.assertEqual(papers[0].year, 2010)
        self.assertEqual(nxt, "1")

        end = xml.replace("<opensearch:totalResults>2</opensearch:totalResults>", "<opensearch:totalResults>1</opensearch:totalResults>")
        _, total_end, nxt_end = parse_arxiv_feed(end, 0)
        self.assertEqual(total_end, 1)
        self.assertIsNone(nxt_end)


class IngestSkipTests(unittest.TestCase):
    def test_skips_known_fulltext_before_download(self) -> None:
        existing = _paper("known-1", doi="10.1000/known", fulltext="x" * 120)
        store.upsert_paper(existing)
        incoming = _paper("known-2", doi="10.1000/known", fulltext=None, external_id="other")
        with patch("app.ingest_pipeline.extract_fulltext_from_url") as download:
            stats = ingest_papers([incoming], fetch_pdf=True, pdf_delay_s=0)
        download.assert_not_called()
        self.assertEqual(stats["skipped"], 1)
        self.assertEqual(stats["new"], 0)

    def test_downloads_when_duplicate_has_no_text(self) -> None:
        existing = _paper("thin-1", doi="10.1000/thin", fulltext=None)
        store.upsert_paper(existing)
        incoming = _paper("thin-2", doi="10.1000/thin", title="Title thin-1", external_id="thin-x")
        with patch("app.ingest_pipeline.extract_fulltext_from_url", return_value="y" * 120) as download:
            stats = ingest_papers([incoming], fetch_pdf=True, pdf_delay_s=0)
        download.assert_called_once()
        self.assertEqual(stats["skipped"], 0)
        kept = store.papers["thin-1"]
        self.assertGreater(len(kept.fulltext or ""), 80)


class CrawlStateTests(unittest.TestCase):
    def test_counter_advances_when_year_is_exhausted(self) -> None:
        persistence.set_crawl_year(2010)
        persistence.set_sources(["arxiv"])
        persistence.set_last_run_date(date(2000, 1, 1))
        page = YearPage(papers=[], next_cursor=None, resume_cursor="0", total=0)
        worker = CrawlWorker()
        with patch("app.connectors.arxiv_stub.ArxivConnector.fetch_year", return_value=page), patch.dict(
            "app.crawl.PAGE_DELAY_S",
            {"arxiv": 0, "openalex": 0, "semantic_scholar": 0, "cyberleninka": 0},
        ):
            worker._execute_run()
        self.assertEqual(persistence.get_crawl_year(), date.today().year)
        self.assertEqual(persistence.get_last_run_date(), date.today())
        row = persistence.get_progress(2010, "arxiv")
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "done")
        status = crawl_status()
        self.assertEqual(status["year"], date.today().year)
        self.assertEqual(status["phase"], "closed")
        self.assertEqual(status["by_source"][0]["source"], "arxiv")

    def test_api_window_note_is_kept(self) -> None:
        persistence.set_crawl_year(date.today().year)
        persistence.set_sources(["semantic_scholar"])
        page = YearPage(
            papers=[],
            next_cursor=None,
            resume_cursor="1000",
            total=50000,
            exhausted_note="исчерпано по лимиту API",
        )
        worker = CrawlWorker()
        with patch(
            "app.connectors.semantic_scholar_stub.SemanticScholarConnector.fetch_year",
            return_value=page,
        ), patch.dict(
            "app.crawl.PAGE_DELAY_S",
            {"arxiv": 0, "openalex": 0, "semantic_scholar": 0, "cyberleninka": 0},
        ):
            worker._one_page(date.today().year, "semantic_scholar")
        row = persistence.get_progress(date.today().year, "semantic_scholar")
        self.assertEqual(row["status"], "done")
        self.assertEqual(row["note"], "исчерпано по лимиту API")


if __name__ == "__main__":
    unittest.main()

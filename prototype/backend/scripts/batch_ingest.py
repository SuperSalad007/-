"""Пакетная загрузка корпуса для эксперимента гл. 5.

Примеры:
  python scripts/batch_ingest.py --query "semantic search" --sources arxiv,cyberleninka --limit 15
  python scripts/batch_ingest.py --queries-file scripts/batch_queries.txt --sources arxiv,cyberleninka --limit 18 --target 500
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.connectors import (  # noqa: E402
    ArxivConnector,
    CyberleninkaConnector,
    OpenAlexConnector,
    SemanticScholarConnector,
)
from app.ingest_pipeline import ingest_papers  # noqa: E402
from app.store import store  # noqa: E402

MAP = {
    "arxiv": ArxivConnector,
    "openalex": OpenAlexConnector,
    "s2": SemanticScholarConnector,
    "semantic_scholar": SemanticScholarConnector,
    "cyberleninka": CyberleninkaConnector,
}

LOG_DIR = ROOT / "data" / "logs"


def _load_queries(args: argparse.Namespace) -> list[str]:
    queries: list[str] = []
    if args.queries_file:
        path = Path(args.queries_file)
        if not path.is_file():
            path = ROOT / args.queries_file
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            queries.append(line)
    if args.query:
        queries.insert(0, args.query)
    # unique preserve order
    seen: set[str] = set()
    out: list[str] = []
    for q in queries:
        key = q.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
    return out


def _append_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["ts", "query", "source", "paper_id", "year", "has_fulltext", "title"],
        )
        if write_header:
            w.writeheader()
        for row in rows:
            w.writerow(row)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--query", default="")
    p.add_argument("--queries-file", default="")
    p.add_argument("--sources", default="arxiv,cyberleninka")
    p.add_argument("--limit", type=int, default=15)
    p.add_argument("--target", type=int, default=0, help="Stop when corpus size >= target")
    p.add_argument("--no-pdf", action="store_true")
    p.add_argument("--pdf-delay", type=float, default=1.0)
    args = p.parse_args()

    queries = _load_queries(args)
    if not queries:
        p.error("Specify --query and/or --queries-file")

    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    session = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    csv_path = LOG_DIR / f"ingest_{session}.csv"
    summary_path = LOG_DIR / f"ingest_{session}_summary.json"

    print(f"start papers={len(store.papers)} fulltext={store.with_fulltext} target={args.target or '-'}")
    session_stats: list[dict] = []

    for q in queries:
        if args.target and len(store.papers) >= args.target:
            print(f"target {args.target} reached, stop")
            break
        print(f"\n### query: {q}")
        for name in sources:
            if args.target and len(store.papers) >= args.target:
                break
            cls = MAP.get(name)
            if not cls:
                print(f"skip unknown source: {name}")
                continue
            print(f"=== {name} ===")
            before = len(store.papers)
            try:
                papers = cls().fetch(q, limit=args.limit)
            except Exception as exc:  # noqa: BLE001
                print(f"fetch error: {exc}")
                continue
            stats = ingest_papers(papers, fetch_pdf=not args.no_pdf, pdf_delay_s=args.pdf_delay)
            print(stats)
            rows = []
            for pid in stats.get("paper_ids") or []:
                paper = store.papers.get(pid)
                if not paper:
                    continue
                rows.append(
                    {
                        "ts": datetime.now(timezone.utc).isoformat(),
                        "query": q,
                        "source": name,
                        "paper_id": pid,
                        "year": paper.year,
                        "has_fulltext": int(bool(paper.fulltext and len(paper.fulltext) > 80)),
                        "title": (paper.title or "")[:180],
                    }
                )
            if rows:
                _append_csv(csv_path, rows)
            session_stats.append(
                {
                    "query": q,
                    "source": name,
                    "fetched": stats.get("fetched", 0),
                    "accepted": stats.get("accepted", 0),
                    "with_fulltext": stats.get("with_fulltext", 0),
                    "papers_before": before,
                    "papers_after": len(store.papers),
                }
            )
            time.sleep(0.5)

    summary = {
        "session": session,
        "papers": len(store.papers),
        "with_fulltext": store.with_fulltext,
        "fulltext_pct": round(100.0 * store.with_fulltext / max(1, len(store.papers)), 1),
        "chunks": len(store.chunks),
        "csv": str(csv_path),
        "steps": session_stats,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== DONE ===")
    print(json.dumps({k: summary[k] for k in ("papers", "with_fulltext", "fulltext_pct", "chunks")}, ensure_ascii=False))
    print(f"log: {csv_path}")
    print(f"summary: {summary_path}")


if __name__ == "__main__":
    main()

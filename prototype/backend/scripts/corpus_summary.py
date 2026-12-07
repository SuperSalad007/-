"""Сводка качества корпуса: N, fulltext%, годы, источники.

  python scripts/corpus_summary.py
  python scripts/corpus_summary.py --out data/logs/corpus_summary.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.store import store  # noqa: E402


def build_summary() -> dict:
    years = Counter()
    sources = Counter()
    signals_ready = 0
    for p in store.papers.values():
        years[p.year] += 1
        sources[p.source] += 1
        if p.fulltext and len(p.fulltext) > 80:
            signals_ready += 1

    year_now = datetime.now().year
    horizon_years = [y for y in range(year_now - 14, year_now + 1) if years.get(y, 0) > 0]
    n = len(store.papers)
    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "papers": n,
        "chunks": len(store.chunks),
        "with_fulltext": store.with_fulltext,
        "fulltext_pct": round(100.0 * store.with_fulltext / max(1, n), 1),
        "ccs_nodes": len(store.ccs_nodes),
        "search_backend": store.search_backend,
        "sources": dict(sources),
        "years": {str(k): years[k] for k in sorted(years)},
        "nonzero_years_last_15": len(horizon_years),
        "year_span": [min(years) if years else None, max(years) if years else None],
        "ready_for_ch5_demo": n >= 200 and store.with_fulltext >= 120 and len(horizon_years) >= 8,
        "ready_for_ch5_full": n >= 500 and store.with_fulltext >= 300 and len(horizon_years) >= 10,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="")
    args = p.parse_args()
    summary = build_summary()
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"wrote {out}")


if __name__ == "__main__":
    main()

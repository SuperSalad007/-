"""Оценка главы 5: Precision@10 / nDCG@10 для dense (+ простой BM25).

  python scripts/eval_ch5.py --queries ../experiment/queries.json --bootstrap-gold
  python scripts/eval_ch5.py --queries ../experiment/queries.json --gold ../experiment/gold.json

bootstrap-gold: релевантными считаются top-5 dense по запросу (черновая авторазметка для прогона;
эксперт должен поправить gold.json перед защитой).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.store import store  # noqa: E402

TOKEN_RE = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9]{3,}")


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall((text or "").lower())


def dcg(rels: list[int], k: int = 10) -> float:
    s = 0.0
    for i, r in enumerate(rels[:k], start=1):
        s += (2**r - 1) / math.log2(i + 1)
    return s


def ndcg_at_k(ranked_ids: list[str], relevant: set[str], k: int = 10) -> float:
    gains = [1 if pid in relevant else 0 for pid in ranked_ids[:k]]
    ideal = sorted(gains, reverse=True)
    idcg = dcg(ideal, k)
    if idcg == 0:
        return 0.0
    return dcg(gains, k) / idcg


def precision_at_k(ranked_ids: list[str], relevant: set[str], k: int = 10) -> float:
    if k <= 0:
        return 0.0
    hit = sum(1 for pid in ranked_ids[:k] if pid in relevant)
    return hit / k


def bm25_rank(query: str, top_n: int = 10) -> list[str]:
    """Простой BM25 по title+abstract (baseline для табл. гл. 5)."""
    q_tokens = tokenize(query)
    if not q_tokens or not store.papers:
        return []
    docs = {
        pid: tokenize(f"{p.title} {p.abstract}")
        for pid, p in store.papers.items()
    }
    N = len(docs)
    df: Counter[str] = Counter()
    for toks in docs.values():
        for t in set(toks):
            df[t] += 1
    avgdl = sum(len(t) for t in docs.values()) / max(1, N)
    k1, b = 1.2, 0.75
    scores: dict[str, float] = {}
    q_tf = Counter(q_tokens)
    for pid, toks in docs.items():
        tf = Counter(toks)
        dl = len(toks) or 1
        score = 0.0
        for term, qf in q_tf.items():
            n_q = df.get(term, 0)
            if n_q == 0:
                continue
            idf = math.log(1 + (N - n_q + 0.5) / (n_q + 0.5))
            f = tf.get(term, 0)
            denom = f + k1 * (1 - b + b * dl / avgdl)
            score += idf * (f * (k1 + 1) / denom) * qf
        if score > 0:
            scores[pid] = score
    return [pid for pid, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_n]]


def dense_rank(query: str, top_n: int = 10) -> list[str]:
    _, results, _ = store.search(query, top_n=top_n)
    return [r.paper_id for r in results]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--queries", default="../experiment/queries.json")
    p.add_argument("--gold", default="../experiment/gold.json")
    p.add_argument("--bootstrap-gold", action="store_true")
    p.add_argument("--out", default="../experiment/metrics_report.json")
    args = p.parse_args()

    q_path = Path(args.queries)
    if not q_path.is_file():
        q_path = ROOT / args.queries
    g_path = Path(args.gold)
    if not g_path.is_file():
        g_path = ROOT / args.gold
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / args.out

    queries = json.loads(q_path.read_text(encoding="utf-8"))
    gold: dict[str, list[str]] = {}
    if g_path.is_file() and not args.bootstrap_gold:
        gold = json.loads(g_path.read_text(encoding="utf-8"))

    if args.bootstrap_gold or not gold:
        print("bootstrap gold from dense top-5 (черновик для прогона)")
        for q in queries:
            ranked = dense_rank(q["text"], top_n=5)
            gold[q["id"]] = ranked
        g_path.parent.mkdir(parents=True, exist_ok=True)
        g_path.write_text(json.dumps(gold, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {g_path}")

    rows = []
    dense_p, dense_n, bm25_p, bm25_n = [], [], [], []
    latencies = []
    for q in queries:
        qid = q["id"]
        relevant = set(gold.get(qid) or [])
        t0 = time.perf_counter()
        dense_ids = dense_rank(q["text"], top_n=10)
        latencies.append(time.perf_counter() - t0)
        bm25_ids = bm25_rank(q["text"], top_n=10)
        dp = precision_at_k(dense_ids, relevant, 10)
        dn = ndcg_at_k(dense_ids, relevant, 10)
        bp = precision_at_k(bm25_ids, relevant, 10)
        bn = ndcg_at_k(bm25_ids, relevant, 10)
        dense_p.append(dp)
        dense_n.append(dn)
        bm25_p.append(bp)
        bm25_n.append(bn)
        rows.append(
            {
                "id": qid,
                "query": q["text"],
                "n_relevant": len(relevant),
                "dense_p10": round(dp, 4),
                "dense_ndcg10": round(dn, 4),
                "bm25_p10": round(bp, 4),
                "bm25_ndcg10": round(bn, 4),
                "dense_latency_s": round(latencies[-1], 3),
            }
        )
        print(f"{qid}: dense P@10={dp:.3f} nDCG={dn:.3f} | bm25 P@10={bp:.3f} nDCG={bn:.3f}")

    report = {
        "corpus_papers": len(store.papers),
        "corpus_fulltext": store.with_fulltext,
        "gold_note": "bootstrap top-5 dense" if args.bootstrap_gold or True else "expert",
        "macro": {
            "dense_precision_at_10": round(sum(dense_p) / max(1, len(dense_p)), 4),
            "dense_ndcg_at_10": round(sum(dense_n) / max(1, len(dense_n)), 4),
            "bm25_precision_at_10": round(sum(bm25_p) / max(1, len(bm25_p)), 4),
            "bm25_ndcg_at_10": round(sum(bm25_n) / max(1, len(bm25_n)), 4),
            "dense_mean_latency_s": round(sum(latencies) / max(1, len(latencies)), 3),
        },
        "per_query": rows,
    }
    # fix gold_note properly
    report["gold_note"] = (
        "auto bootstrap from dense top-5 — заменить экспертной разметкой перед финалом ВКР"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["macro"], ensure_ascii=False, indent=2))
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()

"""In-memory + SQLite корпус; векторный поиск через Chroma."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections import defaultdict
from pathlib import Path

from .chunking import build_chunks_for_paper
from .embeddings import embedding_index
from .models import (
    CCSNode,
    DirectionHit,
    Paper,
    PeriodStat,
    RelatedTopic,
    RelevanceStatus,
    SearchResultItem,
    SignalLevel,
    StatsResponse,
    YearStat,
)
from . import persistence

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
LOAD_SEED_PAPERS = os.environ.get("LOAD_SEED_PAPERS", "").lower() in {"1", "true", "yes"}


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9]{3,}", text.lower())}


_EXPAND = {
    "семантический": {"semantic", "dense", "embedding", "embeddings"},
    "поиск": {"search", "retrieval", "retriever"},
    "научных": {"scientific", "scholarly", "research"},
    "публикаций": {"publications", "papers", "documents", "literature"},
    "векторных": {"vector", "embedding", "embeddings", "dense"},
    "представлений": {"embeddings", "representation", "representations"},
    "статей": {"papers", "articles", "documents"},
    "литературы": {"literature", "papers"},
    "классификац": {"classification", "categorization", "ccs"},
}


def _expand_tokens(tokens: set[str]) -> set[str]:
    out = set(tokens)
    for tok in tokens:
        for key, extras in _EXPAND.items():
            if key in tok or tok in key:
                out |= extras
    return out


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def _overlap_score(query_tokens: set[str], doc_tokens: set[str]) -> float:
    if not query_tokens or not doc_tokens:
        return 0.0
    inter = len(query_tokens & doc_tokens)
    coverage = inter / len(query_tokens)
    return 0.5 * _jaccard(query_tokens, doc_tokens) + 0.5 * coverage


def _norm_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.lower()).strip()


class Store:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.papers: dict[str, Paper] = {}
        self.chunks: list[dict] = []
        self.ccs_nodes: dict[str, CCSNode] = {}
        self.search_backend = "jaccard"
        self._doi_index: dict[str, str] = {}
        self._ext_index: dict[str, str] = {}
        self._title_year_index: dict[tuple[str, int], str] = {}
        self._load_seed()

    @property
    def with_fulltext(self) -> int:
        return sum(1 for p in self.papers.values() if p.fulltext and len(p.fulltext) > 80)

    def _load_seed(self) -> None:
        ccs_path = DATA_DIR / "ccs_seed.json"
        if ccs_path.exists():
            for row in json.loads(ccs_path.read_text(encoding="utf-8")):
                node = CCSNode(**row)
                self.ccs_nodes[node.id] = node
        self._refresh_ccs_index()

        # восстановление из SQLite
        for paper in persistence.load_all_papers():
            if paper.is_oa and paper.url_oa:
                self._upsert_memory(paper, persist=False)

        if LOAD_SEED_PAPERS:
            papers_path = DATA_DIR / "papers_seed.json"
            if papers_path.exists() and not self.papers:
                for row in json.loads(papers_path.read_text(encoding="utf-8")):
                    paper = Paper(**row)
                    if not paper.is_oa:
                        continue
                    self.upsert_paper(paper)

        if embedding_index.ready:
            self.search_backend = "chroma"

    def _refresh_ccs_index(self) -> None:
        items = [
            (n.id, f"{n.name}. {n.description}")
            for n in self.ccs_nodes.values()
        ]
        embedding_index.set_ccs_index(items)

    def _index_keys(self, paper: Paper) -> None:
        if paper.doi:
            self._doi_index[paper.doi.lower()] = paper.id
        if paper.external_id:
            self._ext_index[f"{paper.source}:{paper.external_id}".lower()] = paper.id
        self._title_year_index[(_norm_title(paper.title), paper.year)] = paper.id

    def find_duplicate_id(self, paper: Paper) -> str | None:
        with self._lock:
            return self._find_duplicate_id(paper)

    def _find_duplicate_id(self, paper: Paper) -> str | None:
        if paper.id in self.papers:
            return paper.id
        if paper.doi and paper.doi.lower() in self._doi_index:
            return self._doi_index[paper.doi.lower()]
        key = f"{paper.source}:{paper.external_id}".lower()
        if paper.external_id and key in self._ext_index:
            return self._ext_index[key]
        ty = (_norm_title(paper.title), paper.year)
        if ty in self._title_year_index:
            return self._title_year_index[ty]
        return None

    def assign_ccs_labels(self, paper: Paper, top_k: int = 3) -> list[str]:
        text = f"{paper.title}\n{paper.abstract}"
        hits = embedding_index.score_ccs(text, top_k=top_k)
        if hits:
            labels = [cid for cid, score in hits if score >= 0.25][:top_k]
            if labels:
                return labels
        # fallback Jaccard
        q = _expand_tokens(_tokenize(text))
        scored: list[tuple[str, float]] = []
        for node in self.ccs_nodes.values():
            score = _overlap_score(q, _tokenize(f"{node.name} {node.description}"))
            scored.append((node.id, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return [cid for cid, s in scored if s > 0.05][:top_k]

    def _upsert_memory(self, paper: Paper, *, persist: bool) -> int:
        with self._lock:
            return self._upsert_memory_locked(paper, persist=persist)

    def _upsert_memory_locked(self, paper: Paper, *, persist: bool) -> int:
        dup = self._find_duplicate_id(paper)
        if dup and dup != paper.id:
            # merge into existing id, keep richer fulltext
            existing = self.papers[dup]
            if paper.fulltext and len(paper.fulltext) > len(existing.fulltext or ""):
                existing.fulltext = paper.fulltext
            if not existing.ccs_labels and paper.ccs_labels:
                existing.ccs_labels = paper.ccs_labels
            paper = existing
        else:
            self.papers[paper.id] = paper

        if not paper.ccs_labels:
            paper.ccs_labels = self.assign_ccs_labels(paper)

        self.chunks = [c for c in self.chunks if c["paper_id"] != paper.id]
        new_chunks = build_chunks_for_paper(
            paper.id, paper.title, paper.abstract, paper.fulltext
        )
        self.chunks.extend(new_chunks)
        embedding_index.delete_paper(paper.id)
        embedding_index.upsert_chunks(new_chunks)
        if embedding_index.ready:
            self.search_backend = "chroma"
        self._index_keys(paper)
        if persist:
            persistence.save_paper(paper)
        return len(new_chunks)

    def upsert_paper(self, paper: Paper) -> int:
        if not paper.is_oa or not paper.url_oa:
            raise ValueError("В корпус принимаются только OA-публикации с url_oa")
        return self._upsert_memory(paper, persist=True)

    def find_directions(self, query: str, top_k: int = 3) -> list[DirectionHit]:
        hits = embedding_index.score_ccs(query, top_k=top_k)
        if hits:
            out = []
            for cid, score in hits:
                node = self.ccs_nodes.get(cid)
                if not node:
                    continue
                out.append(DirectionHit(ccs_id=cid, name=node.name, score=round(float(score), 4)))
            if out:
                return out

        q = _expand_tokens(_tokenize(query))
        scored: list[DirectionHit] = []
        for node in self.ccs_nodes.values():
            text = f"{node.name} {node.description}"
            score = _overlap_score(q, _tokenize(text))
            scored.append(DirectionHit(ccs_id=node.id, name=node.name, score=round(score, 4)))
        scored.sort(key=lambda x: x.score, reverse=True)
        return [d for d in scored if d.score > 0][:top_k] or scored[:top_k]

    def _score_chunks_jaccard(
        self, query: str, direction_ids: set[str]
    ) -> tuple[dict[str, float], dict[str, set[str]], dict[str, float], dict[str, float]]:
        q = _expand_tokens(_tokenize(query))
        paper_scores: dict[str, float] = defaultdict(float)
        paper_signals: dict[str, set[str]] = defaultdict(set)
        abstract_scores: dict[str, float] = defaultdict(float)
        body_scores: dict[str, float] = defaultdict(float)

        for chunk in self.chunks:
            base = _overlap_score(q, _tokenize(chunk["text"]))
            if chunk["chunk_type"] == "abstract":
                base *= 1.25
            paper = self.papers.get(chunk["paper_id"])
            if not paper:
                continue
            boost = 1.15 if direction_ids and set(paper.ccs_labels) & direction_ids else 1.0
            score = base * boost
            if score <= 0.02:
                continue
            paper_scores[paper.id] = max(paper_scores[paper.id], score)
            paper_signals[paper.id].add(chunk["chunk_type"])
            if chunk["chunk_type"] == "abstract":
                abstract_scores[paper.id] = max(abstract_scores[paper.id], score)
            else:
                body_scores[paper.id] = max(body_scores[paper.id], score)
        return paper_scores, paper_signals, abstract_scores, body_scores

    def _score_chunks_chroma(
        self, query: str, direction_ids: set[str]
    ) -> tuple[dict[str, float], dict[str, set[str]], dict[str, float], dict[str, float]] | None:
        hits = embedding_index.query(query, n_results=min(80, max(20, len(self.chunks) or 20)))
        if not hits:
            return None
        paper_scores: dict[str, float] = defaultdict(float)
        paper_signals: dict[str, set[str]] = defaultdict(set)
        abstract_scores: dict[str, float] = defaultdict(float)
        body_scores: dict[str, float] = defaultdict(float)

        for hit in hits:
            pid = hit.get("paper_id")
            paper = self.papers.get(pid) if pid else None
            if not paper:
                continue
            base = float(hit["score"])
            ctype = hit.get("chunk_type") or "body"
            if ctype == "abstract":
                base *= 1.15
            boost = 1.1 if direction_ids and set(paper.ccs_labels) & direction_ids else 1.0
            score = max(0.0, min(1.0, base * boost))
            if score <= 0.05:
                continue
            paper_scores[paper.id] = max(paper_scores[paper.id], score)
            paper_signals[paper.id].add(ctype)
            if ctype == "abstract":
                abstract_scores[paper.id] = max(abstract_scores[paper.id], score)
            else:
                body_scores[paper.id] = max(body_scores[paper.id], score)

        if not paper_scores:
            return None
        self.search_backend = "chroma"
        return paper_scores, paper_signals, abstract_scores, body_scores

    def related_topics(self, directions: list[DirectionHit], limit: int = 3) -> list[RelatedTopic]:
        """Смежные рубрики (соседи/дети в CCS) + пример статьи из корпуса."""
        primary = {d.ccs_id for d in directions[:3]}
        candidates: list[CCSNode] = []
        for node in self.ccs_nodes.values():
            if node.id in primary:
                continue
            if node.parent_id in primary or any(
                self.ccs_nodes.get(pid) and self.ccs_nodes[pid].parent_id == node.id for pid in primary
            ):
                candidates.append(node)
            elif node.parent_id and any(
                self.ccs_nodes.get(p) and self.ccs_nodes[p].parent_id == node.parent_id for p in primary
            ):
                candidates.append(node)
        # если соседей мало — добираем следующие CCS по сходству с запросом направлений
        if len(candidates) < limit:
            for d in directions:
                parent = self.ccs_nodes.get(d.ccs_id)
                if not parent:
                    continue
                for node in self.ccs_nodes.values():
                    if node.id in primary or node in candidates:
                        continue
                    if node.parent_id == parent.parent_id or node.parent_id == parent.id:
                        candidates.append(node)
        out: list[RelatedTopic] = []
        seen: set[str] = set()
        for node in candidates:
            if node.id in seen:
                continue
            seen.add(node.id)
            example_title = ""
            example_url = ""
            for paper in self.papers.values():
                if node.id in (paper.ccs_labels or []):
                    example_title = paper.title
                    example_url = paper.url_oa
                    break
            out.append(
                RelatedTopic(
                    ccs_id=node.id,
                    name=node.name,
                    reason=f"смежно с {', '.join(sorted(primary)[:2])}",
                    example_title=example_title,
                    example_url=example_url,
                )
            )
            if len(out) >= limit:
                break
        return out

    def search(
        self, query: str, top_n: int = 10
    ) -> tuple[list[DirectionHit], list[SearchResultItem], list[RelatedTopic]]:
        with self._lock:
            return self._search_locked(query, top_n)

    def _search_locked(
        self, query: str, top_n: int = 10
    ) -> tuple[list[DirectionHit], list[SearchResultItem], list[RelatedTopic]]:
        directions = self.find_directions(query)
        direction_ids = {d.ccs_id for d in directions if d.score >= 0.2}

        scored = None
        if embedding_index.ensure():
            if not embedding_index.ccs_ready and self.ccs_nodes:
                self._refresh_ccs_index()
            if embedding_index.count() == 0 and self.chunks:
                logger.info("Reindexing %s chunks into Chroma", len(self.chunks))
                for pid in list(self.papers.keys()):
                    embedding_index.delete_paper(pid)
                embedding_index.upsert_chunks(self.chunks)
            scored = self._score_chunks_chroma(query, direction_ids)
        if scored is None:
            self.search_backend = "jaccard"
            scored = self._score_chunks_jaccard(query, direction_ids)

        paper_scores, paper_signals, abstract_scores, body_scores = scored
        ranked = sorted(paper_scores.items(), key=lambda x: x[1], reverse=True)[:top_n]
        results: list[SearchResultItem] = []
        for i, (pid, score) in enumerate(ranked, start=1):
            paper = self.papers[pid]
            signals = paper_signals[pid]
            if "abstract" in signals and "body" in signals and body_scores[pid] >= 0.08:
                signal = SignalLevel.abstract_body
            elif "body" in signals and body_scores[pid] >= abstract_scores[pid]:
                signal = SignalLevel.body
            else:
                signal = SignalLevel.abstract

            a, b = abstract_scores[pid], body_scores[pid]
            high_a, high_b, med = (0.45, 0.35, 0.28) if self.search_backend == "chroma" else (0.18, 0.12, 0.1)
            if a >= high_a and b >= high_b:
                rel = RelevanceStatus.high
            elif max(a, b) >= med:
                rel = RelevanceStatus.medium
            else:
                rel = RelevanceStatus.low

            results.append(
                SearchResultItem(
                    rank=i,
                    paper_id=pid,
                    title=paper.title,
                    year=paper.year,
                    url_oa=paper.url_oa,
                    source=paper.source,
                    ccs_labels=paper.ccs_labels,
                    score=round(score, 4),
                    relevance=rel,
                    signal=signal,
                )
            )
        related = self.related_topics(directions)
        return directions, results, related

    def stats(self, query: str, periods: list[int] | None = None) -> StatsResponse:
        with self._lock:
            return self._stats_locked(query, periods)

    def _stats_locked(self, query: str, periods: list[int] | None = None) -> StatsResponse:
        periods = periods or [3, 5, 10, 15]
        _, results, _ = self._search_locked(query, top_n=max(50, len(self.papers)))
        matched_ids = {r.paper_id for r in results if r.score > 0}
        if not matched_ids:
            matched_ids = set(self.papers.keys())
        from datetime import datetime

        year_now = datetime.now().year
        out_periods: list[PeriodStat] = []
        for p in periods:
            start_year = year_now - p + 1
            count = sum(
                1
                for pid in matched_ids
                if self.papers[pid].year >= start_year and self.papers[pid].year <= year_now
            )
            out_periods.append(PeriodStat(period_years=p, count=count))

        year_counts: dict[int, int] = defaultdict(int)
        for pid in matched_ids:
            y = self.papers[pid].year
            if year_now - 14 <= y <= year_now:
                year_counts[y] += 1

        by_year = [
            YearStat(year=y, count=year_counts.get(y, 0))
            for y in range(year_now - 14, year_now + 1)
        ]
        return StatsResponse(
            query=query,
            periods=out_periods,
            by_year=by_year,
            year_now=year_now,
        )


store = Store()

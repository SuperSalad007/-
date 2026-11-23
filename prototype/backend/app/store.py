"""In-memory хранилище + опциональный векторный поиск (Chroma)."""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from pathlib import Path

from .chunking import build_chunks_for_paper
from .embeddings import embedding_index
from .models import (
    CCSNode,
    DirectionHit,
    Paper,
    PeriodStat,
    RelevanceStatus,
    SearchResultItem,
    SignalLevel,
    StatsResponse,
    YearStat,
)

logger = logging.getLogger(__name__)


DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9]{3,}", text.lower())}


# Каркасная подмена мультиязычных эмбеддингов: расширение RU↔EN для демо-запросов.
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
    """Смесь Jaccard и покрытия терминов запроса (удобнее для коротких запросов)."""
    if not query_tokens or not doc_tokens:
        return 0.0
    inter = len(query_tokens & doc_tokens)
    coverage = inter / len(query_tokens)
    return 0.5 * _jaccard(query_tokens, doc_tokens) + 0.5 * coverage


class Store:
    def __init__(self) -> None:
        self.papers: dict[str, Paper] = {}
        self.chunks: list[dict] = []
        self.ccs_nodes: dict[str, CCSNode] = {}
        self.search_backend = "jaccard"
        self._load_seed()

    def _load_seed(self) -> None:
        ccs_path = DATA_DIR / "ccs_seed.json"
        papers_path = DATA_DIR / "papers_seed.json"
        if ccs_path.exists():
            for row in json.loads(ccs_path.read_text(encoding="utf-8")):
                node = CCSNode(**row)
                self.ccs_nodes[node.id] = node
        if papers_path.exists():
            for row in json.loads(papers_path.read_text(encoding="utf-8")):
                paper = Paper(**row)
                if not paper.is_oa:
                    continue
                self.upsert_paper(paper)
        # если Chroma поднялась после seed — убедимся, что бэкенд отмечен
        if embedding_index.ready:
            self.search_backend = "chroma"

    def upsert_paper(self, paper: Paper) -> int:
        if not paper.is_oa or not paper.url_oa:
            raise ValueError("В корпус принимаются только OA-публикации с url_oa")
        self.papers[paper.id] = paper
        self.chunks = [c for c in self.chunks if c["paper_id"] != paper.id]
        new_chunks = build_chunks_for_paper(
            paper.id, paper.title, paper.abstract, paper.fulltext
        )
        self.chunks.extend(new_chunks)
        embedding_index.delete_paper(paper.id)
        embedding_index.upsert_chunks(new_chunks)
        if embedding_index.ready:
            self.search_backend = "chroma"
        return len(new_chunks)

    def find_directions(self, query: str, top_k: int = 3) -> list[DirectionHit]:
        q = _expand_tokens(_tokenize(query))
        scored: list[DirectionHit] = []
        for node in self.ccs_nodes.values():
            text = f"{node.name} {node.description}"
            score = _overlap_score(q, _tokenize(text))
            if node.name.lower() in query.lower() or any(
                w in node.name.lower() for w in query.lower().split() if len(w) > 4
            ):
                score = max(score, 0.35)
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
        hits = embedding_index.query(query, n_results=min(80, max(20, len(self.chunks))))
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

    def search(self, query: str, top_n: int = 10) -> tuple[list[DirectionHit], list[SearchResultItem]]:
        directions = self.find_directions(query)
        direction_ids = {d.ccs_id for d in directions if d.score >= 0.15}

        scored = None
        if embedding_index.ensure():
            # ленивая доиндексация, если коллекция пуста после сбоя на старте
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
            # пороги: для cosine similarity ниже, чем у Jaccard-заглушки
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
        return directions, results

    def stats(self, query: str, periods: list[int] | None = None) -> StatsResponse:
        periods = periods or [3, 5, 10, 15]
        _, results = self.search(query, top_n=max(50, len(self.papers)))
        # статистика по близким к запросу статьям (score > 0)
        matched_ids = {r.paper_id for r in results if r.score > 0}
        if not matched_ids:
            matched_ids = set(self.papers.keys())
        from datetime import datetime

        year_now = datetime.now().year
        # Горизонт N лет: year_now - N + 1 … year_now (последний год — текущий)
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

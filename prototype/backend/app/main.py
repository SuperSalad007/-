from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .connectors import (
    ArxivConnector,
    CyberleninkaConnector,
    OpenAlexConnector,
    SemanticScholarConnector,
)
from .crawl import crawl_status, set_crawl_sources, worker
from .ingest_pipeline import ingest_papers
from .models import IngestRequest, IngestResponse, SearchResponse, StatsResponse
from .store import store

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    worker.start()
    yield
    worker.stop()


app = FastAPI(
    title="OA Scientific Source Recommender",
    description="ИС подбора релевантных OA-публикаций: полный текст, CCS, k-NN",
    version="0.2.0",
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_CONNECTORS = {
    "arxiv": ArxivConnector,
    "openalex": OpenAlexConnector,
    "semantic_scholar": SemanticScholarConnector,
    "s2": SemanticScholarConnector,
    "cyberleninka": CyberleninkaConnector,
}


def _frontend_file(name: str) -> FileResponse:
    path = FRONTEND_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"Frontend file not found: {path}")
    return FileResponse(path)


class CrawlSourcesBody(BaseModel):
    sources: list[str] = Field(default_factory=list)


@app.get("/crawl/status")
def get_crawl_status() -> dict:
    return crawl_status()


@app.post("/crawl/sources")
def post_crawl_sources(body: CrawlSourcesBody) -> dict:
    try:
        saved = set_crawl_sources(body.sources)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Неизвестный источник: {exc}") from exc
    return {"sources": saved}


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "papers": len(store.papers),
        "chunks": len(store.chunks),
        "with_fulltext": store.with_fulltext,
        "ccs_nodes": len(store.ccs_nodes),
        "search_backend": store.search_backend,
    }


@app.post("/ingest", response_model=IngestResponse)
def ingest(payload: IngestRequest) -> IngestResponse:
    paper = payload.paper
    if not paper.is_oa:
        raise HTTPException(status_code=400, detail="Принимаются только OA-статьи (is_oa=true)")
    if not paper.url_oa:
        raise HTTPException(status_code=400, detail="Требуется url_oa")
    try:
        n = store.upsert_paper(paper)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return IngestResponse(ok=True, paper_id=paper.id, chunks_created=n, message="accepted")


def _run_source_ingest(source: str, q: str, limit: int, fetch_pdf: bool) -> dict:
    cls = _CONNECTORS.get(source)
    if not cls:
        raise HTTPException(status_code=400, detail=f"Unknown source: {source}")
    try:
        papers = cls().fetch(q, limit=limit)
    except Exception as exc:
        # для multi-source не роняем весь запрос — возвращаем пустой результат источника
        return {
            "ok": False,
            "source": source,
            "query": q,
            "error": str(exc),
            "fetched": 0,
            "accepted": 0,
            "with_fulltext": 0,
            "chunks_created": 0,
            "paper_ids": [],
            "papers_total": len(store.papers),
            "corpus_fulltext": store.with_fulltext,
        }
    stats = ingest_papers(papers, fetch_pdf=fetch_pdf, pdf_delay_s=1.0)
    return {"ok": True, "source": source, "query": q, **stats}


@app.post("/ingest/arxiv")
def ingest_arxiv(
    q: str = Query(..., min_length=2),
    limit: int = Query(10, ge=1, le=30),
    fetch_pdf: bool = Query(True),
) -> dict:
    return _run_source_ingest("arxiv", q, limit, fetch_pdf)


@app.post("/ingest/openalex")
def ingest_openalex(
    q: str = Query(..., min_length=2),
    limit: int = Query(10, ge=1, le=30),
    fetch_pdf: bool = Query(True),
) -> dict:
    return _run_source_ingest("openalex", q, limit, fetch_pdf)


@app.post("/ingest/semantic-scholar")
def ingest_s2(
    q: str = Query(..., min_length=2),
    limit: int = Query(10, ge=1, le=30),
    fetch_pdf: bool = Query(True),
) -> dict:
    return _run_source_ingest("semantic_scholar", q, limit, fetch_pdf)


@app.post("/ingest/cyberleninka")
def ingest_cyberleninka(
    q: str = Query(..., min_length=2),
    limit: int = Query(5, ge=1, le=15),
    fetch_pdf: bool = Query(True),
) -> dict:
    return _run_source_ingest("cyberleninka", q, limit, fetch_pdf)


@app.post("/ingest/from-sources")
def ingest_from_sources(
    q: str = Query(..., min_length=2),
    sources: str = Query("arxiv", description="Через запятую: arxiv,openalex,s2,cyberleninka"),
    limit: int = Query(8, ge=1, le=20),
    fetch_pdf: bool = Query(True),
) -> dict:
    names = [s.strip().lower() for s in sources.split(",") if s.strip()]
    if not names:
        raise HTTPException(status_code=400, detail="Укажите sources")
    combined = {
        "ok": True,
        "query": q,
        "sources": names,
        "fetched": 0,
        "accepted": 0,
        "with_fulltext": 0,
        "chunks_created": 0,
        "paper_ids": [],
        "by_source": {},
    }
    for name in names:
        alias = "semantic_scholar" if name == "s2" else name
        part = _run_source_ingest(alias, q, limit, fetch_pdf)
        combined["by_source"][alias] = part
        combined["fetched"] += part["fetched"]
        combined["accepted"] += part["accepted"]
        combined["with_fulltext"] += part["with_fulltext"]
        combined["chunks_created"] += part["chunks_created"]
        combined["paper_ids"].extend(part["paper_ids"])
    combined["papers_total"] = len(store.papers)
    combined["corpus_fulltext"] = store.with_fulltext
    return combined


@app.get("/search", response_model=SearchResponse)
def search(q: str = Query(..., min_length=2, description="Тема исследования")) -> SearchResponse:
    directions, results, related = store.search(q, top_n=10)
    return SearchResponse(
        query=q,
        directions=directions,
        related_topics=related,
        results=results,
    )


@app.get("/corpus/summary")
def corpus_summary() -> dict:
    from collections import Counter
    from datetime import datetime

    years = Counter(p.year for p in store.papers.values())
    sources = Counter(p.source for p in store.papers.values())
    year_now = datetime.now().year
    nonzero = sum(1 for y in range(year_now - 14, year_now + 1) if years.get(y, 0) > 0)
    n = len(store.papers)
    return {
        "papers": n,
        "chunks": len(store.chunks),
        "with_fulltext": store.with_fulltext,
        "fulltext_pct": round(100.0 * store.with_fulltext / max(1, n), 1),
        "ccs_nodes": len(store.ccs_nodes),
        "search_backend": store.search_backend,
        "sources": dict(sources),
        "years": {str(k): years[k] for k in sorted(years)},
        "nonzero_years_last_15": nonzero,
        "ready_for_ch5_demo": n >= 200 and store.with_fulltext >= 120 and nonzero >= 8,
        "ready_for_ch5_full": n >= 500 and store.with_fulltext >= 300 and nonzero >= 10,
    }


@app.get("/stats", response_model=StatsResponse)
def stats(q: str = Query(..., min_length=2)) -> StatsResponse:
    return store.stats(q)


@app.get("/ccs")
def list_ccs() -> list[dict]:
    return [n.model_dump() for n in store.ccs_nodes.values()]


@app.get("/")
def ui_index() -> FileResponse:
    return _frontend_file("index.html")


@app.get("/styles.css")
def ui_styles() -> FileResponse:
    return _frontend_file("styles.css")


@app.get("/app.js")
def ui_app_js() -> FileResponse:
    return _frontend_file("app.js")

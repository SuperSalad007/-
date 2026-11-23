from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .connectors import ArxivConnector
from .models import IngestRequest, IngestResponse, SearchResponse, StatsResponse
from .store import store

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"

app = FastAPI(
    title="OA Scientific Source Recommender",
    description="Каркас ИС подбора релевантных OA-публикаций по теме исследования",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _frontend_file(name: str) -> FileResponse:
    path = FRONTEND_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"Frontend file not found: {path}")
    return FileResponse(path)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "papers": len(store.papers),
        "chunks": len(store.chunks),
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


@app.post("/ingest/arxiv")
def ingest_arxiv(
    q: str = Query(..., min_length=2, description="Запрос к arXiv"),
    limit: int = Query(20, ge=1, le=50),
) -> dict:
    try:
        papers = ArxivConnector().fetch(q, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"arXiv API error: {exc}") from exc

    accepted = 0
    chunks_total = 0
    paper_ids: list[str] = []
    for paper in papers:
        try:
            n = store.upsert_paper(paper)
        except ValueError:
            continue
        accepted += 1
        chunks_total += n
        paper_ids.append(paper.id)

    return {
        "ok": True,
        "query": q,
        "fetched": len(papers),
        "accepted": accepted,
        "chunks_created": chunks_total,
        "paper_ids": paper_ids,
        "papers_total": len(store.papers),
    }


@app.get("/search", response_model=SearchResponse)
def search(q: str = Query(..., min_length=2, description="Тема исследования")) -> SearchResponse:
    directions, results = store.search(q, top_n=10)
    return SearchResponse(query=q, directions=directions, results=results)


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

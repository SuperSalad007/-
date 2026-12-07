from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class RelevanceStatus(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"


class SignalLevel(str, Enum):
    abstract = "abstract"
    body = "body"
    abstract_body = "abstract+body"


class CCSNode(BaseModel):
    id: str
    name: str
    description: str = ""
    parent_id: Optional[str] = None


class Paper(BaseModel):
    id: str
    title: str
    abstract: str
    authors: list[str] = Field(default_factory=list)
    year: int
    doi: Optional[str] = None
    url_oa: str
    source: str
    external_id: str
    language: str = "en"
    is_oa: bool = True
    ccs_labels: list[str] = Field(default_factory=list)
    fulltext: Optional[str] = None


class Chunk(BaseModel):
    id: str
    paper_id: str
    text: str
    chunk_type: str  # abstract | body
    ordinal: int


class DirectionHit(BaseModel):
    ccs_id: str
    name: str
    score: float


class RelatedTopic(BaseModel):
    ccs_id: str
    name: str
    reason: str = ""
    example_title: str = ""
    example_url: str = ""


class SearchResultItem(BaseModel):
    rank: int
    paper_id: str
    title: str
    year: int
    url_oa: str
    source: str
    ccs_labels: list[str]
    score: float
    relevance: RelevanceStatus
    signal: SignalLevel


class SearchResponse(BaseModel):
    query: str
    directions: list[DirectionHit]
    related_topics: list[RelatedTopic] = Field(default_factory=list)
    results: list[SearchResultItem]


class PeriodStat(BaseModel):
    period_years: int
    count: int


class YearStat(BaseModel):
    year: int
    count: int


class StatsResponse(BaseModel):
    query: str
    periods: list[PeriodStat]
    by_year: list[YearStat]
    year_now: int


class IngestRequest(BaseModel):
    paper: Paper


class IngestResponse(BaseModel):
    ok: bool
    paper_id: str
    chunks_created: int
    message: str = ""

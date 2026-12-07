from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..models import Paper


@dataclass
class YearPage:
    """Одна страница обхода года. next_cursor is None — страницы кончились."""

    papers: list[Paper] = field(default_factory=list)
    next_cursor: str | None = None
    resume_cursor: str = ""
    total: int | None = None
    exhausted_note: str | None = None


class OAConnector(ABC):
    """Базовый контракт: в корпус только is_oa и url_oa."""

    name: str

    @abstractmethod
    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        raise NotImplementedError

    def fetch_year(self, year: int, cursor: str | None = None, page_size: int = 25) -> YearPage:
        raise NotImplementedError

    def filter_oa(self, papers: list[Paper]) -> list[Paper]:
        return [p for p in papers if p.is_oa and p.url_oa]

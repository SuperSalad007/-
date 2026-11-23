from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Paper


class OAConnector(ABC):
    """Базовый контракт: в корпус только is_oa и url_oa."""

    name: str

    @abstractmethod
    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        raise NotImplementedError

    def filter_oa(self, papers: list[Paper]) -> list[Paper]:
        return [p for p in papers if p.is_oa and p.url_oa]

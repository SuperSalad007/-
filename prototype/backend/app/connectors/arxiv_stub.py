from __future__ import annotations

from ..models import Paper
from .base import OAConnector


class ArxivConnector(OAConnector):
    name = "arxiv"

    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        """Заглушка: сюда подключается arXiv API (http://export.arxiv.org/api/query)."""
        _ = (query, limit)
        return self.filter_oa([])

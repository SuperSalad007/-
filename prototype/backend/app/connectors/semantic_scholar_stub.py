from __future__ import annotations

from ..models import Paper
from .base import OAConnector


class SemanticScholarConnector(OAConnector):
    name = "semantic_scholar"

    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        """Заглушка: Semantic Scholar API, поле openAccessPdf.url."""
        _ = (query, limit)
        return self.filter_oa([])

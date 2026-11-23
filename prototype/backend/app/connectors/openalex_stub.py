from __future__ import annotations

from ..models import Paper
from .base import OAConnector


class OpenAlexConnector(OAConnector):
    name = "openalex"

    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        """Заглушка: OpenAlex API с фильтром is_oa:true (https://docs.openalex.org/)."""
        _ = (query, limit)
        return self.filter_oa([])

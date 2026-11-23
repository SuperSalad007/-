from __future__ import annotations

from ..models import Paper
from .base import OAConnector


class CyberleninkaConnector(OAConnector):
    name = "cyberleninka"

    def fetch(self, query: str, limit: int = 10) -> list[Paper]:
        """
        Задел под КиберЛенинку (RU OA).
        Реальный коннектор: парсинг/официальный канал выгрузки метаданных + full text
        с соблюдением условий использования.
        """
        _ = (query, limit)
        return self.filter_oa([])

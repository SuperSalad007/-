"""Расписание обхода и правила счётчика года. Без сети и без корпуса."""

from __future__ import annotations

from datetime import date, datetime, timedelta

START_YEAR = 2010
RUN_HOUR = 2
DONE_STATUSES = {"done", "error"}

UI_TO_SOURCE = {
    "arxiv": "arxiv",
    "openalex": "openalex",
    "s2": "semantic_scholar",
    "semantic_scholar": "semantic_scholar",
    "cyberleninka": "cyberleninka",
}
SOURCE_TO_UI = {
    "arxiv": "arxiv",
    "openalex": "openalex",
    "semantic_scholar": "s2",
    "cyberleninka": "cyberleninka",
}
SOURCE_LABELS = {
    "arxiv": "arXiv",
    "openalex": "OpenAlex",
    "semantic_scholar": "Semantic Scholar",
    "cyberleninka": "КиберЛенинка",
}


def seconds_until_run(now: datetime, last_completed_on: date | None, hour: int = RUN_HOUR) -> float:
    """0 — запуск сейчас (02:00 уже наступило и сегодня обход не завершался)."""
    slot = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if last_completed_on == now.date():
        nxt = slot + timedelta(days=1)
        if nxt <= now:
            nxt = nxt + timedelta(days=1)
        return max(0.0, (nxt - now).total_seconds())
    if now >= slot:
        return 0.0
    return max(0.0, (slot - now).total_seconds())


def year_is_complete(statuses: list[str]) -> bool:
    """Год закрыт, когда у каждой выбранной площадки статус done или error."""
    if not statuses:
        return False
    return all(status in DONE_STATUSES for status in statuses)


def rescan_cursor(source: str, cursor: str, last_scan_at: str | None) -> str:
    """Курсор повторной проверки уже закрытого года: новые записи, без отката счётчика."""
    if source == "openalex":
        day = (last_scan_at or "1970-01-01")[:10]
        return f"since:{day}"
    if source in {"semantic_scholar", "cyberleninka"}:
        return "0"
    return cursor or "0"


def normalize_sources(names: list[str]) -> list[str]:
    canonical: list[str] = []
    for name in names:
        key = str(name).strip().lower()
        if not key:
            continue
        if key not in UI_TO_SOURCE:
            raise ValueError(key)
        source = UI_TO_SOURCE[key]
        if source not in canonical:
            canonical.append(source)
    return canonical

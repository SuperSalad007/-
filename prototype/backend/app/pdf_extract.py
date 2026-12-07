"""Скачивание OA-PDF и извлечение текста для уровня 2 (full text)."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

PDF_CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "pdfs"
USER_AGENT = "OA-Source-Finder/0.2 (diploma prototype; local)"


def _clean_text(raw: str) -> str:
    text = raw.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_text_from_pdf_bytes(data: bytes) -> str:
    import pymupdf

    doc = pymupdf.open(stream=data, filetype="pdf")
    parts: list[str] = []
    try:
        for page in doc:
            parts.append(page.get_text("text") or "")
    finally:
        doc.close()
    return _clean_text("\n".join(parts))


def _extract_html_text(html: bytes | str, max_chars: int) -> str | None:
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        text = _clean_text(soup.get_text("\n"))
        if len(text) < 120:
            return None
        return text[:max_chars]
    except Exception as exc:  # noqa: BLE001
        logger.warning("HTML extract failed: %s", exc)
        return None


def extract_fulltext_from_url(
    url: str,
    *,
    cache_key: str | None = None,
    timeout: float = 60.0,
    max_chars: int = 200_000,
) -> str | None:
    """Скачивает PDF (или HTML OA-страницу) и возвращает текст. При ошибке — None."""
    if not url:
        return None
    PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = None
    if cache_key:
        safe = re.sub(r"[^\w.\-]+", "_", cache_key)[:120]
        cache_path = PDF_CACHE_DIR / f"{safe}.pdf"
        if cache_path.is_file() and cache_path.stat().st_size > 1000:
            try:
                text = extract_text_from_pdf_bytes(cache_path.read_bytes())
                return text[:max_chars] if text else None
            except Exception as exc:  # noqa: BLE001
                logger.warning("PDF cache read failed %s: %s", cache_path, exc)

    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(url, headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()
            data = resp.content
            ctype = (resp.headers.get("content-type") or "").lower()

        if data[:5].startswith(b"%PDF"):
            if cache_path is not None:
                cache_path.write_bytes(data)
            text = extract_text_from_pdf_bytes(data)
            if text and len(text) >= 80:
                return text[:max_chars]
            return None

        head = data.lstrip()[:200].lower()
        if "html" in ctype or head.startswith(b"<") or b"<html" in head:
            return _extract_html_text(data, max_chars)

        logger.warning("Unsupported content at %s (ctype=%s len=%s)", url, ctype, len(data))
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Fulltext extract failed for %s: %s", url, exc)
        return None

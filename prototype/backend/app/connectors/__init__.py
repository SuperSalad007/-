"""Коннекторы источников OA (arXiv — рабочий; остальные — заглушки)."""

from .base import OAConnector
from .arxiv_stub import ArxivConnector
from .openalex_stub import OpenAlexConnector
from .semantic_scholar_stub import SemanticScholarConnector
from .cyberleninka_stub import CyberleninkaConnector

__all__ = [
    "OAConnector",
    "ArxivConnector",
    "OpenAlexConnector",
    "SemanticScholarConnector",
    "CyberleninkaConnector",
]

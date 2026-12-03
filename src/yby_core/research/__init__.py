"""Pesquisa YBY: persistência, radar e dossiê de evidências."""

from __future__ import annotations

from src.yby_core.research.dossier_builder import (
    EvidenceDossierBuilder,
    build_evidence_dossier,
    format_src_tag,
)
from src.yby_core.research.radar_harvester import RadarHarvester
from src.yby_core.research.repository import (
    EMBEDDING_DIM,
    CouncilDebateRecord,
    EvolutionLogRecord,
    ResearchRepository,
    SourceCreate,
    SourceRecord,
)

__all__ = [
    "EMBEDDING_DIM",
    "CouncilDebateRecord",
    "EvidenceDossierBuilder",
    "EvolutionLogRecord",
    "RadarHarvester",
    "ResearchRepository",
    "SourceCreate",
    "SourceRecord",
    "build_evidence_dossier",
    "format_src_tag",
]

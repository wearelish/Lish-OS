"""Repository Intelligence API — /api/v1/repository

Routes
------
POST /api/v1/repository/analyze          — submit a repo for analysis
GET  /api/v1/repository                  — list all analyses
GET  /api/v1/repository/{id}             — full analysis record
GET  /api/v1/repository/{id}/summary     — condensed project summary

Analysis jobs run in the background (asyncio.to_thread).  Poll the GET
endpoint until ``status`` is ``COMPLETED`` or ``FAILED``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.core.logging import get_logger
from app.repository.analyzer import RepositoryAnalyzer, get_analyses_store
from app.repository.summary_generator import ProjectSummaryGenerator
from app.schemas.repository import (
    AnalysisListItemSchema,
    AnalysisStatus,
    AnalyzeRepositoryRequest,
    RepositoryAnalysisSchema,
    ProjectSummarySchema,
)

router = APIRouter(prefix="/repository", tags=["repository"])
logger = get_logger(__name__)

# Module-level singleton — one analyzer instance is sufficient
_analyzer = RepositoryAnalyzer()
_summary_gen = ProjectSummaryGenerator()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _require(analysis_id: str) -> dict[str, Any]:
    record = _analyzer.get(analysis_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis '{analysis_id}' not found.",
        )
    return record


def _to_schema(record: dict[str, Any]) -> RepositoryAnalysisSchema:
    """Convert a raw analysis dict to the full response schema."""
    return RepositoryAnalysisSchema.model_validate(record)


def _to_summary(record: dict[str, Any]) -> ProjectSummarySchema:
    """Derive the condensed summary from a completed analysis record."""
    summary_dict = _summary_gen.generate_summary(record)
    return ProjectSummarySchema.model_validate(summary_dict)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post(
    "/analyze",
    response_model=RepositoryAnalysisSchema,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a repository for analysis",
    response_description="Analysis record in RUNNING state; poll GET /{id} for results.",
)
async def analyze_repository(body: AnalyzeRepositoryRequest) -> RepositoryAnalysisSchema:
    """Start a background repository intelligence analysis.

    The analysis runs asynchronously.  The response is returned immediately
    with ``status: RUNNING``.  Poll ``GET /repository/{id}`` until the status
    is ``COMPLETED`` or ``FAILED``.

    Returns 400 if the path does not exist or is not a directory.
    """
    import os
    if not os.path.isdir(body.path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Path does not exist or is not a directory: {body.path}",
        )

    analysis_id = await _analyzer.start(
        path=body.path,
        include_dependency_graph=body.include_dependency_graph,
        max_file_size_kb=body.max_file_size_kb,
        exclude_dirs=body.exclude_dirs,
    )

    logger.info(
        "repository analysis started",
        analysis_id=analysis_id,
        path=body.path,
    )

    record = _require(analysis_id)
    return _to_schema(record)


@router.get(
    "",
    response_model=list[AnalysisListItemSchema],
    summary="List all repository analyses",
)
async def list_analyses() -> list[AnalysisListItemSchema]:
    """Return all repository analyses in reverse-chronological order."""
    return [
        AnalysisListItemSchema.model_validate(r)
        for r in _analyzer.list_all()
    ]


@router.get(
    "/{analysis_id}",
    response_model=RepositoryAnalysisSchema,
    summary="Get full analysis record",
)
async def get_analysis(analysis_id: str) -> RepositoryAnalysisSchema:
    """Return the full analysis record for *analysis_id*.

    Poll this endpoint until ``status`` is ``COMPLETED`` or ``FAILED``.
    """
    return _to_schema(_require(analysis_id))


@router.get(
    "/{analysis_id}/summary",
    response_model=ProjectSummarySchema,
    summary="Get condensed project summary",
)
async def get_summary(analysis_id: str) -> ProjectSummarySchema:
    """Return the condensed project summary for a completed analysis.

    Returns 202 if the analysis is still running.
    Returns 404 if *analysis_id* does not exist.
    """
    record = _require(analysis_id)
    if record["status"] == AnalysisStatus.RUNNING:
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail="Analysis is still running. Retry shortly.",
        )
    if record["status"] == AnalysisStatus.FAILED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Analysis failed: {record.get('error', 'unknown error')}",
        )
    return _to_summary(record)

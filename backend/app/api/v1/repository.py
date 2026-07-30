"""Repository Intelligence API — /api/v1/repository

Routes
------
POST /api/v1/repository/analyze          — submit a repo for analysis
GET  /api/v1/repository                  — list all analyses
GET  /api/v1/repository/{id}             — full analysis record
GET  /api/v1/repository/{id}/summary     — condensed project summary

PHASE 1: Knowledge Graph Routes
GET  /api/v1/repository/{id}/knowledge-graph  — get repository knowledge graph
GET  /api/v1/repository/{id}/impact-analysis  — analyze impact of potential changes

PHASE 3: Safe Editing Routes
POST /api/v1/repository/{id}/safe-edit    — execute safe file editing operations
GET  /api/v1/repository/{id}/safe-recommendations — get safe modification recommendations
GET  /api/v1/repository/{id}/validate-integrity   — validate workspace integrity

Analysis jobs run in the background (asyncio.to_thread).  Poll the GET
endpoint until ``status`` is ``COMPLETED`` or ``FAILED``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.core.logging import get_logger
from app.repository.analyzer import RepositoryAnalyzer
from app.repository.summary_generator import ProjectSummaryGenerator
from app.schemas.repository import (
    AnalysisListItemSchema,
    AnalysisStatus,
    AnalyzeRepositoryRequest,
    ProjectSummarySchema,
    RepositoryAnalysisSchema,
)
# PHASE 3: Import safe editing components
from app.employees.safe_editing.safe_editing_engine import SafeEditingEngine, SafeEditRequest, SafeEditResult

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
async def analyze_repository(
    body: AnalyzeRepositoryRequest,
) -> RepositoryAnalysisSchema:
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
    return [AnalysisListItemSchema.model_validate(r) for r in _analyzer.list_all()]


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
    "/{analysis_id}/knowledge-graph",
    response_model=dict[str, Any],
    summary="Get repository knowledge graph",
)
async def get_knowledge_graph(analysis_id: str) -> dict[str, Any]:
    """Return the repository knowledge graph for autonomous engineering.
    
    The knowledge graph provides comprehensive repository understanding including:
    - Module dependencies and relationships
    - Circular dependency detection
    - Unused file identification  
    - Ownership and responsibility mapping
    - Architecture layer violations
    - Safe modification zones
    - Risk assessment per module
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
    
    return record.get("knowledge_graph", {})


@router.get(
    "/{analysis_id}/impact-analysis",
    response_model=dict[str, Any], 
    summary="Analyze impact of potential changes",
)
async def analyze_impact(
    analysis_id: str,
    file_paths: str = "",  # Query parameter with comma-separated file paths
) -> dict[str, Any]:
    """Analyze the impact of changing specific files.
    
    Given a list of file paths, returns all files that could be affected
    by changes to those files, categorized by architecture layer and ownership.
    """
    record = _require(analysis_id)
    if record["status"] != AnalysisStatus.COMPLETED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Analysis must be completed to perform impact analysis",
        )
    
    kg_data = record.get("knowledge_graph", {})
    if not kg_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Knowledge graph not available for this analysis",
        )
    
    # Parse file paths from query parameter
    paths_to_analyze = [p.strip() for p in file_paths.split(",") if p.strip()] if file_paths else []
    
    if not paths_to_analyze:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No file paths provided for impact analysis",
        )
    
    # For now, return a simplified impact analysis based on the knowledge graph
    # In a full implementation, we'd recreate the KnowledgeGraphQueryEngine
    modules = kg_data.get("modules", {})
    impacted_files = set(paths_to_analyze)
    
    # Simple dependency following (this would be more sophisticated in the real query engine)
    for file_path in paths_to_analyze:
        if file_path in modules:
            # Add files that might be affected (this is a simplified version)
            module_data = modules[file_path]
            # In real implementation, would follow the full dependency chain
    
    return {
        "requested_files": paths_to_analyze,
        "total_impacted_files": len(impacted_files),
        "impacted_files": list(impacted_files),
        "analysis_note": "Simplified impact analysis - full implementation requires query engine reconstruction",
    }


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


# ── PHASE 3: Safe Editing Endpoints ─────────────────────────────────────────


class SafeEditRequestAPI(BaseModel):
    """API request model for safe editing operations."""
    
    files: list[dict[str, Any]]  # List of {file_path, operation_type, content}
    validate_before: bool = True
    validate_after: bool = True
    rollback_on_failure: bool = True
    max_risk_level: str = "medium"  # minimal, low, medium, high, critical
    description: str | None = None


@router.post(
    "/{analysis_id}/safe-edit",
    response_model=dict[str, Any],
    summary="Execute safe file editing operations",
)
async def execute_safe_edit(
    analysis_id: str,
    request: SafeEditRequestAPI,
) -> dict[str, Any]:
    """Execute safe file editing operations with comprehensive safety measures.
    
    Features:
    - Automatic backup creation before modifications
    - Impact analysis using repository knowledge graph  
    - Comprehensive validation (syntax, imports, formatting)
    - Automatic rollback on validation failures
    - Risk assessment with configurable safety levels
    - Atomic transactions for multi-file operations
    """
    record = _require(analysis_id)
    
    # Get the repository path from the analysis record
    repo_path = record.get("path")
    if not repo_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository path not found in analysis record",
        )
    
    # Initialize safe editing engine for this repository
    safe_editor = SafeEditingEngine(repo_path)
    
    # Convert API request to internal request format
    safe_edit_request = SafeEditRequest(
        files=request.files,
        validate_before=request.validate_before,
        validate_after=request.validate_after,
        rollback_on_failure=request.rollback_on_failure,
        max_risk_level=request.max_risk_level,
        description=request.description,
    )
    
    try:
        # Execute the safe editing operation
        result = await safe_editor.execute_safe_edit(safe_edit_request)
        
        logger.info(
            "safe edit operation completed",
            analysis_id=analysis_id,
            transaction_id=result.transaction_id,
            success=result.success,
            files_modified=result.files_modified,
        )
        
        return result.model_dump()
    
    except Exception as e:
        logger.error(
            "safe edit operation failed",
            analysis_id=analysis_id,
            error=str(e),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Safe editing operation failed: {e}",
        )


@router.get(
    "/{analysis_id}/safe-recommendations",
    response_model=dict[str, Any],
    summary="Get safe modification recommendations",
)
async def get_safe_recommendations(
    analysis_id: str,
    file_paths: str = "",  # Query parameter with comma-separated file paths
) -> dict[str, Any]:
    """Get recommendations for safely modifying the specified files.
    
    Returns:
    - Files categorized by risk level (safe, caution, high-risk)
    - Recommended modification order
    - Required test files
    - Backup and validation requirements
    """
    record = _require(analysis_id)
    
    repo_path = record.get("path")
    if not repo_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository path not found in analysis record",
        )
    
    # Parse file paths from query parameter
    paths_to_analyze = [p.strip() for p in file_paths.split(",") if p.strip()] if file_paths else []
    
    if not paths_to_analyze:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No file paths provided for safe modification recommendations",
        )
    
    try:
        # Initialize safe editing engine
        safe_editor = SafeEditingEngine(repo_path)
        
        # Get recommendations
        recommendations = await safe_editor.get_safe_modification_recommendations(paths_to_analyze)
        
        return recommendations
    
    except Exception as e:
        logger.error(
            "failed to get safe recommendations",
            analysis_id=analysis_id,
            error=str(e),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get safe modification recommendations: {e}",
        )


@router.get(
    "/{analysis_id}/validate-integrity",
    response_model=dict[str, Any],
    summary="Validate workspace integrity",
)
async def validate_workspace_integrity(analysis_id: str) -> dict[str, Any]:
    """Validate the integrity of the entire workspace.
    
    Performs comprehensive validation of all code files including:
    - Syntax validation
    - Import validation 
    - Formatting validation
    - Overall integrity scoring
    - Identification of problematic files
    """
    record = _require(analysis_id)
    
    repo_path = record.get("path")
    if not repo_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository path not found in analysis record",
        )
    
    try:
        # Initialize safe editing engine
        safe_editor = SafeEditingEngine(repo_path)
        
        # Validate workspace integrity
        integrity_report = await safe_editor.validate_workspace_integrity()
        
        logger.info(
            "workspace integrity validation completed",
            analysis_id=analysis_id,
            total_files=integrity_report.get("total_files", 0),
            integrity_score=integrity_report.get("integrity_score", 0),
        )
        
        return integrity_report
    
    except Exception as e:
        logger.error(
            "workspace integrity validation failed",
            analysis_id=analysis_id,
            error=str(e),
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Workspace integrity validation failed: {e}",
        )

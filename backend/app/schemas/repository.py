"""Pydantic schemas for the Repository Intelligence API.

These are the HTTP-facing data shapes for repository analysis results.
Business logic lives in app/repository/; these are pure serialisation
contracts.

Classes
-------
AnalysisStatus          — lifecycle state of an analysis job.
LanguageInfo            — a detected programming language.
FrameworkInfo           — a detected framework or library.
DependencyNode          — a node in the internal dependency graph.
ArchitectureLayer       — a detected architectural layer.
EntryPoint              — a detected application entry point.
ApiRoute                — a detected HTTP API route.
DatabaseInfo            — a detected database or data store.
CiCdInfo                — a detected CI/CD system.
TestingInfo             — a detected testing framework.
ConfigFileInfo          — a detected configuration file.
ProjectRisk             — a potential project risk or code smell.
AnalyzeRepositoryRequest — POST /repository/analyze request body.
RepositoryAnalysisSchema — Full analysis record returned from GET /repository/{id}.
ProjectSummarySchema    — Condensed summary returned from GET /repository/{id}/summary.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import Field

from app.schemas.base import BaseSchema

# needed for RepositoryAnalysisSchema model_config override
from pydantic import ConfigDict  # noqa: F401


# ── Enums ─────────────────────────────────────────────────────────────────────


class AnalysisStatus(str, Enum):
    """Lifecycle state of a repository analysis job."""

    PENDING    = "PENDING"
    RUNNING    = "RUNNING"
    COMPLETED  = "COMPLETED"
    FAILED     = "FAILED"


# ── Sub-schemas ───────────────────────────────────────────────────────────────


class LanguageInfo(BaseSchema):
    """A programming language detected in the repository."""

    name: str          = Field(description="Language name, e.g. 'Python'.")
    file_count: int    = Field(default=0, description="Number of source files.")
    line_count: int    = Field(default=0, description="Total lines of source code.")
    percentage: float  = Field(default=0.0, description="Percentage of total source lines.")
    extensions: list[str] = Field(default_factory=list, description="File extensions found.")


class FrameworkInfo(BaseSchema):
    """A detected framework, library, or platform."""

    name: str           = Field(description="Framework name, e.g. 'FastAPI'.")
    category: str       = Field(description="Category: web, orm, testing, ci, etc.")
    language: str       = Field(description="Primary language the framework is for.")
    confidence: float   = Field(default=1.0, ge=0.0, le=1.0,
                                description="Detection confidence 0–1.")
    detected_via: str   = Field(default="", description="File/pattern that triggered detection.")


class DependencyNode(BaseSchema):
    """A node in the internal import / dependency graph."""

    module: str              = Field(description="Module or package name.")
    file_path: str           = Field(description="Relative path of the source file.")
    imports: list[str]       = Field(default_factory=list,
                                     description="Modules imported by this file.")
    imported_by: list[str]   = Field(default_factory=list,
                                     description="Files that import this module.")
    is_entry_point: bool     = Field(default=False)
    is_external: bool        = Field(default=False,
                                     description="True if this is a third-party package.")


class ArchitectureLayer(BaseSchema):
    """An architectural layer / pattern detected in the repository."""

    name: str            = Field(description="Layer name: controllers, services, models, etc.")
    file_paths: list[str] = Field(default_factory=list,
                                  description="Relative paths of files belonging to this layer.")
    pattern: str         = Field(default="",
                                 description="Pattern/keyword that triggered detection.")


class EntryPoint(BaseSchema):
    """A detected application entry point."""

    file_path: str   = Field(description="Relative path to the entry-point file.")
    entry_type: str  = Field(description="Type: main, app, manage, index, router, etc.")
    language: str    = Field(default="")
    framework: str   = Field(default="", description="Associated framework if known.")


class ApiRoute(BaseSchema):
    """A detected HTTP API route definition."""

    method: str      = Field(description="HTTP method: GET, POST, PUT, DELETE, PATCH.")
    path: str        = Field(description="Route path, e.g. '/api/v1/users'.")
    file_path: str   = Field(description="Relative file path where the route is defined.")
    line_no: int     = Field(default=0)
    framework: str   = Field(default="")


class DatabaseInfo(BaseSchema):
    """A detected database or data store."""

    name: str          = Field(description="Database name: PostgreSQL, Redis, SQLite, etc.")
    db_type: str       = Field(description="Type: relational, cache, document, vector, etc.")
    detected_via: str  = Field(default="")


class CiCdInfo(BaseSchema):
    """A detected CI/CD system."""

    system: str       = Field(description="System name: GitHub Actions, GitLab CI, etc.")
    file_path: str    = Field(description="Config file path.")
    stages: list[str] = Field(default_factory=list, description="Detected pipeline stages.")


class TestingInfo(BaseSchema):
    """A detected testing framework and associated test files."""

    framework: str        = Field(description="Testing framework: pytest, jest, vitest, etc.")
    language: str         = Field(default="")
    config_file: str      = Field(default="", description="Test config file if present.")
    test_directories: list[str] = Field(default_factory=list)
    test_file_count: int  = Field(default=0)


class ConfigFileInfo(BaseSchema):
    """A detected configuration file."""

    file_path: str   = Field(description="Relative path to the config file.")
    config_type: str = Field(description="Type: dockerfile, docker-compose, env, requirements, etc.")
    exists: bool     = Field(default=True)


class ProjectRisk(BaseSchema):
    """A potential risk or issue detected in the project."""

    severity: str    = Field(description="Severity: low, medium, high, critical.")
    category: str    = Field(description="Category: security, quality, documentation, deps, etc.")
    message: str     = Field(description="Human-readable description of the risk.")
    file_path: str   = Field(default="")


# ── Request / response schemas ────────────────────────────────────────────────


class AnalyzeRepositoryRequest(BaseSchema):
    """Request body for POST /api/v1/repository/analyze."""

    path: str = Field(
        description="Absolute or relative path to the local repository root.",
    )
    include_dependency_graph: bool = Field(
        default=True,
        description="Whether to build the full import/dependency graph.",
    )
    max_file_size_kb: int = Field(
        default=512,
        ge=1,
        le=10240,
        description="Skip files larger than this size (KB) during content analysis.",
    )
    exclude_dirs: list[str] = Field(
        default_factory=lambda: [
            ".git", "node_modules", "__pycache__", ".venv", "venv",
            "dist", "build", ".next", "target", "vendor",
        ],
        description="Directory names to exclude from scanning.",
    )


class RepositoryAnalysisSchema(BaseSchema):
    """Full analysis record — returned from GET /api/v1/repository/{id}."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="ignore",   # internal fields like all_file_paths are silently dropped
    )

    analysis_id: str                       = Field(description="Unique analysis UUID.")
    status: AnalysisStatus                 = Field(description="Current analysis status.")
    path: str                              = Field(description="Analysed repository path.")
    project_name: str                      = Field(default="")
    project_type: str                      = Field(default="unknown",
                                                   description="web, api, cli, library, etc.")
    created_at: datetime                   = Field(description="When analysis was requested.")
    completed_at: datetime | None          = Field(default=None)
    duration_ms: float                     = Field(default=0.0)
    error: str | None                      = Field(default=None)

    # Detected properties
    languages: list[LanguageInfo]          = Field(default_factory=list)
    primary_language: str                  = Field(default="")
    frameworks: list[FrameworkInfo]        = Field(default_factory=list)
    databases: list[DatabaseInfo]          = Field(default_factory=list)
    entry_points: list[EntryPoint]         = Field(default_factory=list)
    api_routes: list[ApiRoute]             = Field(default_factory=list)
    architecture_layers: list[ArchitectureLayer] = Field(default_factory=list)
    dependency_graph: list[DependencyNode] = Field(default_factory=list)
    config_files: list[ConfigFileInfo]     = Field(default_factory=list)
    ci_cd: list[CiCdInfo]                  = Field(default_factory=list)
    testing: list[TestingInfo]             = Field(default_factory=list)
    risks: list[ProjectRisk]               = Field(default_factory=list)

    # File statistics
    total_files: int                       = Field(default=0)
    total_lines: int                       = Field(default=0)
    total_dirs: int                        = Field(default=0)

    # Health
    health_score: int                      = Field(default=0, ge=0, le=100,
                                                   description="Overall project health 0–100.")
    health_breakdown: dict[str, int]       = Field(default_factory=dict)


class ProjectSummarySchema(BaseSchema):
    """Condensed project summary — returned from GET /api/v1/repository/{id}/summary."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="ignore",
    )

    analysis_id: str              = Field(description="Parent analysis UUID.")
    project_name: str             = Field(default="")
    project_type: str             = Field(default="unknown")
    primary_language: str         = Field(default="")
    languages: list[str]          = Field(default_factory=list,
                                          description="Language names only.")
    frameworks: list[str]         = Field(default_factory=list,
                                          description="Framework names only.")
    databases: list[str]          = Field(default_factory=list)
    architecture: list[str]       = Field(default_factory=list,
                                          description="Detected layer names.")
    entry_points: list[str]       = Field(default_factory=list,
                                          description="Entry-point file paths.")
    has_tests: bool                = Field(default=False)
    has_ci_cd: bool                = Field(default=False)
    has_docker: bool               = Field(default=False)
    has_documentation: bool        = Field(default=False)
    api_route_count: int           = Field(default=0)
    total_files: int               = Field(default=0)
    total_lines: int               = Field(default=0)
    health_score: int              = Field(default=0, ge=0, le=100)
    risks: list[str]               = Field(default_factory=list,
                                          description="Risk messages (high/critical only).")
    build_tools: list[str]         = Field(default_factory=list)
    package_managers: list[str]    = Field(default_factory=list)
    missing_documentation: list[str] = Field(default_factory=list)
    overview: str                  = Field(default="",
                                           description="One-paragraph human-readable summary.")


class AnalysisListItemSchema(BaseSchema):
    """Compact record for the analysis list endpoint."""

    analysis_id: str         = Field()
    status: AnalysisStatus   = Field()
    path: str                = Field()
    project_name: str        = Field(default="")
    project_type: str        = Field(default="unknown")
    primary_language: str    = Field(default="")
    health_score: int        = Field(default=0)
    created_at: datetime     = Field()
    completed_at: datetime | None = Field(default=None)
    duration_ms: float       = Field(default=0.0)

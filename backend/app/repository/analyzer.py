"""RepositoryAnalyzer — top-level orchestrator for repository intelligence.

Coordinates the five sub-analyzers in the correct order:
    1. FileAnalyzer       — recursive file scan, language detection
    2. FrameworkDetector  — manifest + import-based framework detection
    3. DependencyAnalyzer — import graph construction
    4. ArchitectureAnalyzer — layer, route, and DB detection
    5. ProjectSummaryGenerator — health scoring and risk detection

All CPU/IO work runs inside ``asyncio.to_thread`` so it never blocks the
event loop.  The in-memory result store (_ANALYSES) is identical in
pattern to the task API store.

Public API
----------
    analyzer = RepositoryAnalyzer()
    analysis_id = await analyzer.start(path, options)   # fires background task
    record      = analyzer.get(analysis_id)             # poll result
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.repository.architecture_analyzer import ArchitectureAnalyzer
from app.repository.dependency_analyzer import DependencyAnalyzer
from app.repository.file_analyzer import FileAnalyzer
from app.repository.framework_detector import FrameworkDetector
from app.repository.summary_generator import ProjectSummaryGenerator
from app.repository.knowledge_graph import KnowledgeGraphBuilder, KnowledgeGraphQueryEngine

logger = get_logger(__name__)

# ── In-memory store (same pattern as task API) ────────────────────────────────
_ANALYSES: dict[str, dict[str, Any]] = {}


def get_analyses_store() -> dict[str, dict[str, Any]]:
    """Return the shared in-memory analysis store (test-accessible)."""
    return _ANALYSES


class RepositoryAnalyzer:
    """Orchestrates all sub-analyzers for a full repository intelligence pass.

    Args:
        max_file_size_kb:  Files larger than this are skipped for content
                           analysis.  Default 512 KB.
        exclude_dirs:      Directory names to exclude from scanning.
        max_source_lines:  Maximum source lines sampled per file for import
                           and route scanning.  Default 500.
    """

    def __init__(
        self,
        max_file_size_kb: int = 512,
        exclude_dirs: list[str] | None = None,
        max_source_lines: int = 500,
    ) -> None:
        self._max_file_size_kb = max_file_size_kb
        self._exclude_dirs = exclude_dirs
        self._max_source_lines = max_source_lines

        self._file_analyzer = FileAnalyzer(max_file_size_kb, exclude_dirs)
        self._fw_detector = FrameworkDetector()
        self._dep_analyzer = DependencyAnalyzer()
        self._arch_analyzer = ArchitectureAnalyzer()
        self._summary_gen = ProjectSummaryGenerator()
        self._kg_builder = KnowledgeGraphBuilder("")  # Will be set per analysis

    # ── Public API ────────────────────────────────────────────────────────────

    async def start(
        self,
        path: str,
        include_dependency_graph: bool = True,
        max_file_size_kb: int | None = None,
        exclude_dirs: list[str] | None = None,
    ) -> str:
        """Create an analysis record and launch a background analysis task.

        Args:
            path:                    Absolute path to the repository root.
            include_dependency_graph: Whether to build the full import graph.
            max_file_size_kb:        Override per-call file-size limit.
            exclude_dirs:            Override per-call exclude list.

        Returns:
            analysis_id: UUID string — use with ``get()`` to poll results.
        """
        analysis_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        _ANALYSES[analysis_id] = {
            "analysis_id": analysis_id,
            "status": "RUNNING",
            "path": path,
            "project_name": Path(path).name,
            "project_type": "unknown",
            "created_at": now,
            "completed_at": None,
            "duration_ms": 0.0,
            "error": None,
            "languages": [],
            "primary_language": "",
            "frameworks": [],
            "databases": [],
            "entry_points": [],
            "api_routes": [],
            "architecture_layers": [],
            "dependency_graph": [],
            "config_files": [],
            "ci_cd": [],
            "testing": [],
            "risks": [],
            "total_files": 0,
            "total_lines": 0,
            "total_dirs": 0,
            "health_score": 0,
            "health_breakdown": {},
            "all_file_paths": [],
            # PHASE 1: Repository Intelligence fields
            "knowledge_graph": {},
            "circular_dependencies": [],
            "unused_files": [],
            "ownership_distribution": {},
            "architectural_violations": [],
            "safe_modification_zones": [],
        }

        asyncio.create_task(
            self._run(
                analysis_id=analysis_id,
                path=path,
                include_dependency_graph=include_dependency_graph,
                max_file_size_kb=max_file_size_kb or self._max_file_size_kb,
                exclude_dirs=exclude_dirs or self._exclude_dirs,
            )
        )
        return analysis_id

    @staticmethod
    def get(analysis_id: str) -> dict[str, Any] | None:
        """Return the analysis record for *analysis_id*, or ``None``."""
        return _ANALYSES.get(analysis_id)

    @staticmethod
    def list_all() -> list[dict[str, Any]]:
        """Return all analysis records in reverse-chronological order."""
        return sorted(
            _ANALYSES.values(),
            key=lambda r: r.get("created_at", ""),
            reverse=True,
        )

    # ── Pipeline ──────────────────────────────────────────────────────────────

    async def _run(
        self,
        analysis_id: str,
        path: str,
        include_dependency_graph: bool,
        max_file_size_kb: int,
        exclude_dirs: list[str] | None,
    ) -> None:
        """Run the full analysis pipeline in a thread pool."""
        t0 = time.monotonic()
        record = _ANALYSES[analysis_id]

        try:
            result = await asyncio.to_thread(
                self._analyse_sync,
                path=path,
                include_dependency_graph=include_dependency_graph,
                max_file_size_kb=max_file_size_kb,
                exclude_dirs=exclude_dirs,
            )
            elapsed = (time.monotonic() - t0) * 1000
            result["duration_ms"] = round(elapsed, 1)
            result["completed_at"] = datetime.now(UTC).isoformat()
            result["status"] = "COMPLETED"
            record.update(result)

            logger.info(
                "repository analysis complete",
                analysis_id=analysis_id,
                path=path,
                duration_ms=round(elapsed, 1),
                files=result.get("total_files"),
                score=result.get("health_score"),
            )

        except Exception as exc:
            elapsed = (time.monotonic() - t0) * 1000
            record["status"] = "FAILED"
            record["error"] = str(exc)
            record["duration_ms"] = round(elapsed, 1)
            record["completed_at"] = datetime.now(UTC).isoformat()
            logger.error(
                "repository analysis failed",
                analysis_id=analysis_id,
                path=path,
                error=str(exc),
            )

    def _analyse_sync(
        self,
        path: str,
        include_dependency_graph: bool,
        max_file_size_kb: int,
        exclude_dirs: list[str] | None,
    ) -> dict[str, Any]:
        """Synchronous analysis pipeline — runs in a thread pool worker.

        Steps:
        1. Validate path
        2. File scan (FileAnalyzer)
        3. Framework detection (FrameworkDetector)
        4. Dependency graph (DependencyAnalyzer)
        5. Architecture layers, routes, DBs (ArchitectureAnalyzer)
        6. CI/CD extraction
        7. Testing extraction
        8. Risk detection + health scoring (ProjectSummaryGenerator)
        """
        root = Path(path).resolve()
        if not root.is_dir():
            raise ValueError(f"Not a directory: {path}")

        # ── Step 1: File scan ─────────────────────────────────────────────────
        file_ana = FileAnalyzer(
            max_file_size_kb=max_file_size_kb,
            exclude_dirs=exclude_dirs,
        )
        scan = file_ana.scan(root)

        # Build source_lines dict (capped) for downstream content analysis
        source_lines: dict[str, list[str]] = {}
        for finfo in scan.files:
            if finfo.language in (
                "Python",
                "TypeScript",
                "JavaScript",
                "Go",
                "Rust",
                "Java",
                "Kotlin",
                "PHP",
                "Ruby",
            ):
                try:
                    with open(
                        finfo.absolute_path, encoding="utf-8", errors="ignore"
                    ) as fh:
                        source_lines[finfo.path] = [
                            l.rstrip() for l in fh.readlines()[: self._max_source_lines]
                        ]
                except OSError:
                    pass

        # File paths set (for framework file-signal detection)
        file_signal_set = {f.path for f in scan.files}

        # ── Step 2: Language stats ────────────────────────────────────────────
        total_lines = sum(f.line_count for f in scan.files)
        lang_list = self._build_language_list(scan.language_stats, total_lines)
        primary_language = lang_list[0]["name"] if lang_list else ""

        # ── Step 3: Framework detection ───────────────────────────────────────
        frameworks = self._fw_detector.detect(
            root=root,
            file_signal_set=file_signal_set,
            source_lines=source_lines,
            max_file_size_kb=max_file_size_kb,
        )

        # ── Step 4: Dependency graph ──────────────────────────────────────────
        dep_graph: list[dict[str, Any]] = []
        if include_dependency_graph:
            dep_graph = self._dep_analyzer.analyze(root, source_lines)

        # ── Step 5: Architecture analysis ─────────────────────────────────────
        all_file_paths = [f.path for f in scan.files]
        arch_layers = self._arch_analyzer.analyze_layers(all_file_paths)
        api_routes = self._arch_analyzer.detect_api_routes(source_lines)

        # ── Step 6: Database detection ────────────────────────────────────────
        env_content = self._read_env_file(root)
        config_paths = [c.file_path for c in scan.config_files]
        databases = self._arch_analyzer.detect_databases(
            source_lines, config_paths, env_content
        )

        # ── Step 7: Config / CI-CD / Testing ─────────────────────────────────
        config_files = [
            {"file_path": c.file_path, "config_type": c.config_type}
            for c in scan.config_files
        ]
        ci_cd = self._build_cicd(scan)
        testing = self._build_testing(scan, frameworks)
        entry_points = self._build_entry_points(scan)

        # ── Step 8: Health scoring & risk detection ───────────────────────────
        partial: dict[str, Any] = {
            "languages": lang_list,
            "frameworks": frameworks,
            "databases": databases,
            "entry_points": entry_points,
            "api_routes": api_routes,
            "architecture_layers": arch_layers,
            "config_files": config_files,
            "ci_cd": ci_cd,
            "testing": testing,
            "total_files": len(scan.files),
            "total_lines": total_lines,
            "total_dirs": scan.total_dirs,
        }
        risks = self._summary_gen.detect_risks(partial)
        partial["risks"] = risks

        score, breakdown = self._summary_gen.score(partial)
        project_type = self._summary_gen.infer_project_type(partial)

        # ── Step 9: Build Knowledge Graph (PHASE 1) ───────────────────────────
        logger.debug("Starting knowledge graph construction...")
        try:
            self._kg_builder.root_path = str(root)
            knowledge_graph = self._kg_builder.build_knowledge_graph(
                dependency_nodes=dep_graph,
                architecture_layers=arch_layers,
                file_analysis=partial,
            )
            
            # Create query engine and extract key insights
            query_engine = KnowledgeGraphQueryEngine(knowledge_graph)
            kg_export = query_engine.export_knowledge_graph()
            safe_zones = query_engine.find_safe_modification_zones()
            violations = query_engine.get_architectural_violations()
            
            logger.info("Knowledge graph built successfully", 
                       modules=len(knowledge_graph.modules),
                       circular_groups=len(knowledge_graph.circular_groups))
        except Exception as e:
            logger.error("Knowledge graph construction failed", error=str(e), exc_info=True)
            # Continue without knowledge graph
            kg_export = {}
            safe_zones = {}
            violations = []
            knowledge_graph = None

        return {
            **partial,
            "project_name": root.name,
            "project_type": project_type,
            "primary_language": primary_language,
            "dependency_graph": dep_graph,
            "health_score": score,
            "health_breakdown": breakdown,
            "all_file_paths": all_file_paths,
            # PHASE 1: Repository Intelligence results
            "knowledge_graph": kg_export,
            "circular_dependencies": knowledge_graph.circular_groups if knowledge_graph else [],
            "unused_files": knowledge_graph.unused_modules if knowledge_graph else [],
            "ownership_distribution": knowledge_graph.ownership_map if knowledge_graph else {},
            "architectural_violations": violations,
            "safe_modification_zones": safe_zones,
        }

    # ── Builder helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _build_language_list(
        lang_stats: dict[str, Any],
        total_lines: int,
    ) -> list[dict[str, Any]]:
        """Convert raw language stats into sorted LanguageInfo-compatible dicts."""
        result: list[dict[str, Any]] = []
        for lang, stats in lang_stats.items():
            pct = (stats["line_count"] / total_lines * 100) if total_lines else 0.0
            result.append(
                {
                    "name": lang,
                    "file_count": stats["file_count"],
                    "line_count": stats["line_count"],
                    "percentage": round(pct, 1),
                    "extensions": stats.get("extensions", []),
                }
            )
        # Sort by line count descending (primary language first)
        result.sort(key=lambda x: x["line_count"], reverse=True)
        # Exclude pure config/doc languages from top-language consideration
        _NON_PRIMARY = {
            "YAML",
            "JSON",
            "TOML",
            "Markdown",
            "reStructuredText",
            "Dockerfile",
            "Makefile",
            "SQL",
        }
        primary_candidates = [l for l in result if l["name"] not in _NON_PRIMARY]
        if primary_candidates:
            # Move the primary candidate to front
            idx = result.index(primary_candidates[0])
            result.insert(0, result.pop(idx))
        return result

    @staticmethod
    def _build_cicd(scan: Any) -> list[dict[str, Any]]:
        """Build CI/CD info list from scan results."""
        seen: dict[str, dict[str, Any]] = {}
        for cf in scan.ci_cd_files:
            system_map = {
                "github-actions": "GitHub Actions",
                "travis-ci": "Travis CI",
                "circleci": "CircleCI",
                "jenkins": "Jenkins",
                "azure-pipelines": "Azure Pipelines",
                "bitbucket": "Bitbucket Pipelines",
            }
            system = system_map.get(cf.config_type, cf.config_type)
            if system not in seen:
                seen[system] = {
                    "system": system,
                    "file_path": cf.file_path,
                    "stages": [],
                }
        return list(seen.values())

    @staticmethod
    def _build_testing(
        scan: Any,
        frameworks: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Derive testing info from framework detection and scan results."""
        result: list[dict[str, Any]] = []
        for fw in frameworks:
            if fw.get("category") != "testing":
                continue
            lang = fw.get("language", "")
            test_dirs = []
            test_count = 0
            for f in scan.files:
                p = f.path.replace("\\", "/").lower()
                if "/test" in p or "/spec" in p or "/tests" in p or "__tests__" in p:
                    test_count += 1
                    d = "/".join(f.path.replace("\\", "/").split("/")[:-1])
                    if d and d not in test_dirs:
                        test_dirs.append(d)
            result.append(
                {
                    "framework": fw["name"],
                    "language": lang,
                    "config_file": fw.get("detected_via", ""),
                    "test_directories": test_dirs[:5],
                    "test_file_count": test_count,
                }
            )
        return result

    @staticmethod
    def _build_entry_points(scan: Any) -> list[dict[str, Any]]:
        """Convert FileInfo entry-point flags to EntryPoint-compatible dicts."""
        result: list[dict[str, Any]] = []
        for f in scan.files:
            if f.is_entry_point:
                result.append(
                    {
                        "file_path": f.path,
                        "entry_type": f.entry_type,
                        "language": f.language,
                        "framework": f.framework_hint,
                    }
                )
        return result

    @staticmethod
    def _read_env_file(root: Path) -> str:
        """Try to read .env or .env.example for DB URL patterns."""
        for name in (".env", ".env.example", ".env.local"):
            p = root / name
            try:
                return p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                pass
        return ""

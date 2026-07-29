"""ProjectSummaryGenerator — condense raw analysis into human-readable summaries.

Responsibilities
----------------
- Compute a 0-100 health score from detected features.
- Generate a one-paragraph plain-English project overview.
- Identify missing documentation, package managers, build tools.
- Surface only high/critical risks in the condensed summary.
- Produce both the full :class:`RepositoryAnalysisSchema` and the
  condensed :class:`ProjectSummarySchema`.

Design
------
Stateless — each call to ``generate()`` / ``score()`` is independent.
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

# ── Health score weights ──────────────────────────────────────────────────────
# Each category contributes up to its max_points.
# Total possible = 100.

_SCORE_WEIGHTS: dict[str, int] = {
    "has_readme": 10,  # README.md present
    "has_tests": 15,  # test framework detected
    "has_ci_cd": 10,  # CI/CD pipeline present
    "has_docker": 10,  # Docker / docker-compose present
    "has_requirements": 5,  # dependency manifest present
    "has_env_example": 5,  # .env.example present
    "has_linting": 5,  # linter config present
    "has_type_hints": 5,  # mypy/pyright/tsconfig detected
    "entry_points": 10,  # at least one entry point detected
    "architecture": 10,  # at least 3 architectural layers
    "low_risk": 5,  # no high/critical risks
    "has_gitignore": 5,  # .gitignore present
    "languages_detected": 5,  # at least one language identified
}

# Config types that imply linting
_LINT_TYPES = frozenset(
    {
        "eslint",
        "prettier",
        "flake8",
        "pylint",
        "mypy",
        "ruff",
        "ruff-config",
    }
)

# Config types that imply type-checking tooling
_TYPE_HINT_TYPES = frozenset(
    {
        "tsconfig",
        "mypy",
        "pyright",
    }
)

# Config types that imply a dependency manifest
_DEP_MANIFEST_TYPES = frozenset(
    {
        "requirements",
        "pyproject",
        "package-json",
        "cargo-toml",
        "go-mod",
        "gemfile",
        "maven-pom",
        "gradle",
        "pipfile",
    }
)

# Config types that count as Docker usage
_DOCKER_TYPES = frozenset({"dockerfile", "docker-compose"})

# Config types that count as CI/CD
_CICD_TYPES = frozenset(
    {
        "github-actions",
        "travis-ci",
        "circleci",
        "jenkins",
        "azure-pipelines",
        "bitbucket",
    }
)

# Docs file names
_DOC_FILES = frozenset(
    {
        "readme.md",
        "readme.rst",
        "readme.txt",
        "readme",
        "docs/index.md",
        "docs/readme.md",
        "documentation.md",
    }
)

# Build tools by framework name
_BUILD_TOOLS = frozenset(
    {
        "make",
        "gradle",
        "maven",
        "npm",
        "yarn",
        "pnpm",
        "cargo",
        "go build",
        "msbuild",
        "ant",
    }
)

# Package managers by config type
_PKG_MANAGERS: dict[str, str] = {
    "requirements": "pip",
    "pyproject": "pip/poetry",
    "pipfile": "pipenv",
    "poetry-lock": "poetry",
    "cargo-toml": "cargo",
    "go-mod": "go modules",
    "gemfile": "bundler",
    "maven-pom": "maven",
    "gradle": "gradle",
    "package-json": "npm",
    "npm-lock": "npm",
    "yarn-lock": "yarn",
    "pnpm-lock": "pnpm",
}


class ProjectSummaryGenerator:
    """Produce a health score and plain-English project summary.

    Args:
        (stateless — no constructor arguments needed)
    """

    # ── Public ────────────────────────────────────────────────────────────────

    def generate_summary(self, analysis: dict[str, Any]) -> dict[str, Any]:
        """Generate a condensed :class:`ProjectSummarySchema`-compatible dict.

        Args:
            analysis: The full analysis dict produced by :class:`RepositoryAnalyzer`.

        Returns:
            Dict matching :class:`~app.schemas.repository.ProjectSummarySchema`.
        """
        config_types = {c["config_type"] for c in analysis.get("config_files", [])}
        ci_cd = analysis.get("ci_cd", [])

        has_docker = bool(config_types & _DOCKER_TYPES)
        has_ci_cd = bool(ci_cd) or bool(config_types & _CICD_TYPES)
        has_readme = self._detect_readme(analysis)
        has_tests = bool(analysis.get("testing", []))
        has_lint = bool(config_types & _LINT_TYPES)
        has_type = bool(config_types & _TYPE_HINT_TYPES)

        score, breakdown = self.score(analysis)

        risks_all = analysis.get("risks", [])
        high_risks = [
            r["message"] for r in risks_all if r.get("severity") in ("high", "critical")
        ]

        missing_docs = self._missing_docs(analysis, has_readme, has_tests, has_ci_cd)
        pkg_managers = self._package_managers(config_types)
        build_tools = self._build_tools(analysis.get("frameworks", []))

        overview = self._generate_overview(analysis, has_docker, has_ci_cd, has_tests)

        return {
            "analysis_id": analysis.get("analysis_id", ""),
            "project_name": analysis.get("project_name", ""),
            "project_type": analysis.get("project_type", "unknown"),
            "primary_language": analysis.get("primary_language", ""),
            "languages": [l["name"] for l in analysis.get("languages", [])],
            "frameworks": [f["name"] for f in analysis.get("frameworks", [])],
            "databases": [d["name"] for d in analysis.get("databases", [])],
            "architecture": [
                a["name"] for a in analysis.get("architecture_layers", [])
            ],
            "entry_points": [e["file_path"] for e in analysis.get("entry_points", [])],
            "has_tests": has_tests,
            "has_ci_cd": has_ci_cd,
            "has_docker": has_docker,
            "has_documentation": has_readme,
            "api_route_count": len(analysis.get("api_routes", [])),
            "total_files": analysis.get("total_files", 0),
            "total_lines": analysis.get("total_lines", 0),
            "health_score": score,
            "risks": high_risks,
            "build_tools": build_tools,
            "package_managers": pkg_managers,
            "missing_documentation": missing_docs,
            "overview": overview,
        }

    def score(self, analysis: dict[str, Any]) -> tuple[int, dict[str, int]]:
        """Compute health score (0-100) with per-category breakdown.

        Args:
            analysis: Full analysis dict.

        Returns:
            Tuple of (total_score, breakdown_dict).
        """
        config_types = {c["config_type"] for c in analysis.get("config_files", [])}
        ci_cd = analysis.get("ci_cd", [])
        all_file_paths = [f.lower() for f in self._all_file_paths(analysis)]

        breakdown: dict[str, int] = {}

        # README
        has_readme = self._detect_readme(analysis)
        breakdown["has_readme"] = _SCORE_WEIGHTS["has_readme"] if has_readme else 0

        # Tests
        has_tests = bool(analysis.get("testing", []))
        breakdown["has_tests"] = _SCORE_WEIGHTS["has_tests"] if has_tests else 0

        # CI/CD
        has_cicd = bool(ci_cd) or bool(config_types & _CICD_TYPES)
        breakdown["has_ci_cd"] = _SCORE_WEIGHTS["has_ci_cd"] if has_cicd else 0

        # Docker
        has_docker = bool(config_types & _DOCKER_TYPES)
        breakdown["has_docker"] = _SCORE_WEIGHTS["has_docker"] if has_docker else 0

        # Requirements / dependency manifest
        has_req = bool(config_types & _DEP_MANIFEST_TYPES)
        breakdown["has_requirements"] = (
            _SCORE_WEIGHTS["has_requirements"] if has_req else 0
        )

        # .env.example
        has_env_ex = "dotenv-example" in config_types
        breakdown["has_env_example"] = (
            _SCORE_WEIGHTS["has_env_example"] if has_env_ex else 0
        )

        # Linting
        has_lint = bool(config_types & _LINT_TYPES)
        breakdown["has_linting"] = _SCORE_WEIGHTS["has_linting"] if has_lint else 0

        # Type hints / type checking
        has_type = bool(config_types & _TYPE_HINT_TYPES)
        breakdown["has_type_hints"] = (
            _SCORE_WEIGHTS["has_type_hints"] if has_type else 0
        )

        # Entry points
        has_ep = bool(analysis.get("entry_points", []))
        breakdown["entry_points"] = _SCORE_WEIGHTS["entry_points"] if has_ep else 0

        # Architecture layers
        layers = analysis.get("architecture_layers", [])
        breakdown["architecture"] = (
            _SCORE_WEIGHTS["architecture"]
            if len(layers) >= 3
            else (_SCORE_WEIGHTS["architecture"] // 2 if layers else 0)
        )

        # Risk penalty
        risks = analysis.get("risks", [])
        high_risks = [r for r in risks if r.get("severity") in ("high", "critical")]
        breakdown["low_risk"] = 0 if high_risks else _SCORE_WEIGHTS["low_risk"]

        # .gitignore
        has_gi = "gitignore" in config_types or any(
            "gitignore" in p for p in all_file_paths
        )
        breakdown["has_gitignore"] = _SCORE_WEIGHTS["has_gitignore"] if has_gi else 0

        # Languages
        has_langs = bool(analysis.get("languages", []))
        breakdown["languages_detected"] = (
            _SCORE_WEIGHTS["languages_detected"] if has_langs else 0
        )

        total = sum(breakdown.values())
        logger.debug("health score computed", score=total, breakdown=breakdown)
        return total, breakdown

    def detect_risks(self, analysis: dict[str, Any]) -> list[dict[str, Any]]:
        """Identify potential risks and code-quality issues.

        Args:
            analysis: Partial or full analysis dict.

        Returns:
            List of dicts matching :class:`~app.schemas.repository.ProjectRisk`.
        """
        risks: list[dict[str, Any]] = []
        config_types = {c["config_type"] for c in analysis.get("config_files", [])}

        # Missing .env.example
        env_files = {c["config_type"] for c in analysis.get("config_files", [])}
        has_dotenv = "dotenv" in env_files
        has_example = "dotenv-example" in env_files
        if has_dotenv and not has_example:
            risks.append(
                {
                    "severity": "high",
                    "category": "security",
                    "message": ".env file present but no .env.example — secrets may be leaked.",
                    "file_path": ".env",
                }
            )

        # No tests
        if not analysis.get("testing"):
            risks.append(
                {
                    "severity": "medium",
                    "category": "quality",
                    "message": "No testing framework detected. Consider adding automated tests.",
                    "file_path": "",
                }
            )

        # No CI/CD
        if not analysis.get("ci_cd") and not bool(config_types & _CICD_TYPES):
            risks.append(
                {
                    "severity": "low",
                    "category": "quality",
                    "message": "No CI/CD pipeline detected.",
                    "file_path": "",
                }
            )

        # No README
        if not self._detect_readme(analysis):
            risks.append(
                {
                    "severity": "medium",
                    "category": "documentation",
                    "message": "No README file found. Consider adding documentation.",
                    "file_path": "",
                }
            )

        # No dependency pinning
        if not bool(config_types & _DEP_MANIFEST_TYPES):
            risks.append(
                {
                    "severity": "high",
                    "category": "deps",
                    "message": "No dependency manifest found (requirements.txt, package.json, etc.).",
                    "file_path": "",
                }
            )

        # No .gitignore
        all_paths = self._all_file_paths(analysis)
        if not any("gitignore" in p.lower() for p in all_paths):
            risks.append(
                {
                    "severity": "medium",
                    "category": "security",
                    "message": "No .gitignore detected — sensitive files may be committed.",
                    "file_path": "",
                }
            )

        return risks

    def infer_project_type(self, analysis: dict[str, Any]) -> str:
        """Infer the project type from frameworks and structure.

        Returns one of: web, api, cli, library, fullstack, monorepo, unknown.
        """
        fw_names = {f["name"].lower() for f in analysis.get("frameworks", [])}
        layers = {a["name"] for a in analysis.get("architecture_layers", [])}
        languages = {l["name"] for l in analysis.get("languages", [])}
        entry_types = {e["entry_type"] for e in analysis.get("entry_points", [])}
        has_routes = bool(analysis.get("api_routes"))

        # Full-stack signals
        has_frontend_fw = bool(
            fw_names & {"react", "next.js", "vue", "angular", "svelte"}
        )
        has_backend_fw = bool(
            fw_names
            & {
                "fastapi",
                "flask",
                "django",
                "express",
                "fastify",
                "nestjs",
                "spring boot",
            }
        )
        if has_frontend_fw and has_backend_fw:
            return "fullstack"

        # API / web backend
        if has_backend_fw or has_routes or "routes" in layers:
            return "api"

        # Frontend SPA
        if has_frontend_fw:
            return "web"

        # CLI
        if "cli" in entry_types or "cli" in fw_names:
            return "cli"

        # Library (no entry point or framework)
        if not entry_types and not has_frontend_fw and not has_backend_fw:
            return "library"

        return "unknown"

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _detect_readme(analysis: dict[str, Any]) -> bool:
        """Return True if a README-like file is present."""
        all_paths = {
            p.lower().replace("\\", "/")
            for p in ProjectSummaryGenerator._all_file_paths(analysis)
        }
        for fname in _DOC_FILES:
            if any(fname in p for p in all_paths):
                return True
        return False

    @staticmethod
    def _all_file_paths(analysis: dict[str, Any]) -> list[str]:
        """Extract all file paths from the analysis dict."""
        paths: list[str] = []
        # Explicitly stored file-path list (populated by RepositoryAnalyzer)
        paths.extend(analysis.get("all_file_paths", []))
        for ep in analysis.get("entry_points", []):
            paths.append(ep.get("file_path", ""))
        for al in analysis.get("architecture_layers", []):
            paths.extend(al.get("file_paths", []))
        for cf in analysis.get("config_files", []):
            paths.append(cf.get("file_path", ""))
        for dep in analysis.get("dependency_graph", []):
            paths.append(dep.get("file_path", ""))
        return [p for p in paths if p]

    @staticmethod
    def _missing_docs(
        analysis: dict[str, Any],
        has_readme: bool,
        has_tests: bool,
        has_ci_cd: bool,
    ) -> list[str]:
        missing: list[str] = []
        if not has_readme:
            missing.append("README.md")
        if not has_tests:
            missing.append("Test suite")
        if not has_ci_cd:
            missing.append("CI/CD pipeline")
        config_types = {c["config_type"] for c in analysis.get("config_files", [])}
        if "dotenv-example" not in config_types:
            missing.append(".env.example")
        return missing

    @staticmethod
    def _package_managers(config_types: set[str]) -> list[str]:
        seen: list[str] = []
        for cfg_type, pm in _PKG_MANAGERS.items():
            if cfg_type in config_types and pm not in seen:
                seen.append(pm)
        return seen

    @staticmethod
    def _build_tools(frameworks: list[dict[str, Any]]) -> list[str]:
        tools: list[str] = []
        for fw in frameworks:
            if fw.get("category") in ("build", "bundler", "package-manager"):
                name = fw.get("name", "")
                if name and name not in tools:
                    tools.append(name)
        return tools

    def _generate_overview(
        self,
        analysis: dict[str, Any],
        has_docker: bool,
        has_ci_cd: bool,
        has_tests: bool,
    ) -> str:
        """Produce a one-paragraph plain-English project description."""
        name = analysis.get("project_name") or "This project"
        ptype = analysis.get("project_type", "unknown")
        lang = analysis.get("primary_language", "")
        fws = [f["name"] for f in analysis.get("frameworks", [])[:3]]
        dbs = [d["name"] for d in analysis.get("databases", [])[:3]]
        routes = len(analysis.get("api_routes", []))
        layers = [a["name"] for a in analysis.get("architecture_layers", [])[:4]]
        score = analysis.get("health_score", 0)

        parts: list[str] = []

        # Opening
        type_str = {
            "api": "API service",
            "web": "web application",
            "fullstack": "full-stack application",
            "cli": "CLI tool",
            "library": "library",
        }.get(ptype, "software project")
        opening = f"{name} is a {type_str}"
        if lang:
            opening += f" written primarily in {lang}"
        if fws:
            opening += f", using {', '.join(fws)}"
        parts.append(opening + ".")

        # API / routes
        if routes:
            parts.append(f"It exposes {routes} API route{'s' if routes != 1 else ''}.")

        # Databases
        if dbs:
            parts.append(f"Data is stored in {', '.join(dbs)}.")

        # Architecture
        if layers:
            parts.append(f"The codebase is structured with {', '.join(layers)} layers.")

        # Infrastructure
        infra: list[str] = []
        if has_docker:
            infra.append("Docker containerisation")
        if has_ci_cd:
            infra.append("CI/CD automation")
        if has_tests:
            infra.append("automated tests")
        if infra:
            parts.append(f"It includes {', '.join(infra)}.")

        # Health
        if score >= 80:
            parts.append(f"Overall project health is excellent ({score}/100).")
        elif score >= 60:
            parts.append(f"Overall project health is good ({score}/100).")
        elif score >= 40:
            parts.append(f"Overall project health is fair ({score}/100).")
        else:
            parts.append(
                f"Overall project health is low ({score}/100); consider adding tests, docs, and CI/CD."
            )

        return " ".join(parts)

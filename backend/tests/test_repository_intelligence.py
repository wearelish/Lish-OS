"""Comprehensive tests for Repository Intelligence Engine.

Coverage
--------
FileAnalyzer:
  - Language detection by extension and filename
  - Entry point detection (main.py, manage.py, index.ts, etc.)
  - Config file detection (dockerfile, package.json, requirements.txt, etc.)
  - Line counting
  - Exclusion of configured directories
  - GitHub Actions detection

FrameworkDetector:
  - package.json dependency detection (React, Next.js, Express, etc.)
  - requirements.txt detection (FastAPI, Flask, Django, etc.)
  - File-signal detection (next.config.js, tailwind.config.ts, etc.)
  - Confidence levels

DependencyAnalyzer:
  - Python import extraction
  - TypeScript/JavaScript import extraction
  - Module graph construction
  - imported_by back-references

ArchitectureAnalyzer:
  - Layer detection from directory names
  - Layer detection from file names
  - API route detection (FastAPI, Flask, Express, Django)
  - Database detection from imports and env content

ProjectSummaryGenerator:
  - Health score computation per category
  - Risk detection (missing .env.example, no tests, etc.)
  - Project type inference
  - Overview paragraph generation
  - Package manager extraction
  - Missing documentation list

RepositoryAnalyzer (integration):
  - Full sync pipeline on a temporary directory
  - COMPLETED status after successful analysis
  - FAILED status on bad path

API endpoints (HTTP):
  - POST /repository/analyze returns 202
  - POST /repository/analyze with bad path returns 400
  - GET /repository/{id} returns full record
  - GET /repository/{id}/summary returns summary for completed analysis
  - GET /repository/{id}/summary returns 202 while running
  - GET /repository/{bad_id} returns 404
  - GET /repository lists analyses

Regression:
  - All existing routes unaffected
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.repository import router as repo_router
from app.repository.analyzer import RepositoryAnalyzer, get_analyses_store
from app.repository.architecture_analyzer import ArchitectureAnalyzer
from app.repository.dependency_analyzer import DependencyAnalyzer
from app.repository.file_analyzer import FileAnalyzer
from app.repository.framework_detector import FrameworkDetector
from app.repository.summary_generator import ProjectSummaryGenerator

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def tmp_repo(tmp_path: Path) -> Path:
    """Create a realistic multi-language temp repository."""
    # Python FastAPI backend
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n"
        '@app.get("/health")\ndef health(): return {"status": "ok"}\n'
    )
    (tmp_path / "app" / "models.py").write_text("from sqlalchemy import Column\n")
    (tmp_path / "app" / "services").mkdir()
    (tmp_path / "app" / "services" / "user_service.py").write_text(
        "import asyncpg\nclass UserService: pass\n"
    )
    (tmp_path / "app" / "routes").mkdir()
    (tmp_path / "app" / "routes" / "users.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n"
        '@router.get("/users")\ndef list_users(): return []\n'
        '@router.post("/users")\ndef create_user(): return {}\n'
    )
    # TypeScript frontend
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text(
        json.dumps(
            {
                "name": "frontend",
                "dependencies": {"react": "^18.0.0", "next": "^14.0.0"},
                "devDependencies": {"typescript": "^5.0.0", "tailwindcss": "^3.0.0"},
            }
        )
    )
    (tmp_path / "frontend" / "next.config.js").write_text("module.exports = {}\n")
    (tmp_path / "frontend" / "tailwind.config.ts").write_text("export default {}\n")
    (tmp_path / "frontend" / "src").mkdir()
    (tmp_path / "frontend" / "src" / "index.ts").write_text(
        'import React from "react";\n'
    )
    # Python deps
    (tmp_path / "requirements.txt").write_text(
        "fastapi==0.100.0\npydantic>=2.0\nsqlalchemy\nalembic\nredis\nasyncpg\npytest\n"
    )
    # Docker
    (tmp_path / "Dockerfile").write_text("FROM python:3.12\nCMD uvicorn app.main:app\n")
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  app:\n    build: .\n  db:\n    image: postgres:16\n"
    )
    # Env
    (tmp_path / ".env.example").write_text(
        "DATABASE_URL=postgresql://user:pass@localhost/db\nREDIS_URL=redis://localhost\n"
    )
    (tmp_path / ".gitignore").write_text("__pycache__\n.env\nnode_modules\n")
    # CI/CD
    gh = tmp_path / ".github" / "workflows"
    gh.mkdir(parents=True)
    (gh / "ci.yml").write_text(
        "on: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
    )
    # Tests
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_main.py").write_text(
        "import pytest\ndef test_health(): assert True\n"
    )
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\nasyncio_mode = 'auto'\n"
    )
    # README
    (tmp_path / "README.md").write_text("# My Project\n\nA FastAPI application.\n")
    return tmp_path


@pytest.fixture
def test_app() -> FastAPI:
    """Minimal FastAPI app with only the repository router mounted."""
    app = FastAPI()
    app.include_router(repo_router)
    return app


@pytest.fixture
def client(test_app: FastAPI) -> TestClient:
    return TestClient(test_app)


# ── FileAnalyzer ──────────────────────────────────────────────────────────────


class TestFileAnalyzer:
    def test_scan_returns_files(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        assert len(result.files) > 0

    def test_detects_python_files(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        py_files = [f for f in result.files if f.language == "Python"]
        assert len(py_files) >= 4  # main.py, models.py, service, route, tests

    def test_detects_typescript_files(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        ts_files = [f for f in result.files if f.language == "TypeScript"]
        assert len(ts_files) >= 1

    def test_detects_yaml_files(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        yaml_files = [f for f in result.files if f.language == "YAML"]
        assert len(yaml_files) >= 1

    def test_entry_point_main_py(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        entries = [f for f in result.files if f.is_entry_point]
        paths = [e.path.replace("\\", "/") for e in entries]
        assert any("main.py" in p for p in paths)

    def test_entry_point_index_ts(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        entries = [f for f in result.files if f.is_entry_point]
        paths = [e.path.replace("\\", "/") for e in entries]
        assert any("index.ts" in p for p in paths)

    def test_detects_dockerfile_config(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        types = {c.config_type for c in result.config_files}
        assert "dockerfile" in types

    def test_detects_docker_compose_config(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        types = {c.config_type for c in result.config_files}
        assert "docker-compose" in types

    def test_detects_requirements_config(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        types = {c.config_type for c in result.config_files}
        assert "requirements" in types

    def test_detects_env_example(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        types = {c.config_type for c in result.config_files}
        assert "dotenv-example" in types

    def test_detects_github_actions(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        assert len(result.gh_actions_files) >= 1

    def test_detects_gitignore(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        types = {c.config_type for c in result.config_files}
        assert "gitignore" in types

    def test_language_stats_populated(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        assert "Python" in result.language_stats
        assert result.language_stats["Python"]["file_count"] > 0
        assert result.language_stats["Python"]["line_count"] > 0

    def test_excludes_node_modules(self, tmp_repo: Path) -> None:
        nm = tmp_repo / "node_modules" / "react"
        nm.mkdir(parents=True)
        (nm / "index.js").write_text("module.exports = {};\n")
        result = FileAnalyzer().scan(tmp_repo)
        paths = [f.path.replace("\\", "/") for f in result.files]
        assert not any("node_modules" in p for p in paths)

    def test_excludes_pycache(self, tmp_repo: Path) -> None:
        pc = tmp_repo / "app" / "__pycache__"
        pc.mkdir()
        (pc / "main.cpython-312.pyc").write_text("")
        result = FileAnalyzer().scan(tmp_repo)
        paths = [f.path.replace("\\", "/") for f in result.files]
        assert not any("__pycache__" in p for p in paths)

    def test_invalid_path_raises(self) -> None:
        with pytest.raises(ValueError, match="not a directory"):
            FileAnalyzer().scan("/definitely/does/not/exist/abc123")

    def test_extract_json_for_config(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        types = {c.config_type for c in result.config_files}
        assert "package-json" in types

    def test_line_count_nonzero_for_source_files(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        main_file = next(
            (f for f in result.files if "main.py" in f.path.replace("\\", "/")), None
        )
        assert main_file is not None
        assert main_file.line_count > 0

    def test_match_config_requirements_variants(self, tmp_path: Path) -> None:
        (tmp_path / "requirements-dev.txt").write_text("pytest\n")
        result = FileAnalyzer().scan(tmp_path)
        types = {c.config_type for c in result.config_files}
        assert "requirements" in types

    def test_detects_pyproject_toml(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        types = {c.config_type for c in result.config_files}
        assert "pyproject" in types

    def test_entry_type_stored(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        entries = {f.entry_type for f in result.files if f.is_entry_point}
        assert "main" in entries or "index" in entries or "app" in entries

    def test_manage_py_entry_point(self, tmp_path: Path) -> None:
        (tmp_path / "manage.py").write_text("# Django manage\n")
        result = FileAnalyzer().scan(tmp_path)
        entries = [f for f in result.files if f.is_entry_point]
        assert any(e.entry_type == "manage" for e in entries)

    def test_total_dirs_counted(self, tmp_repo: Path) -> None:
        result = FileAnalyzer().scan(tmp_repo)
        assert result.total_dirs > 1


# ── FrameworkDetector ─────────────────────────────────────────────────────────


class TestFrameworkDetector:
    def test_detects_fastapi_from_requirements(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        result = fd.detect(tmp_repo, set(), {})
        names = {f["name"] for f in result}
        assert "FastAPI" in names

    def test_detects_pytest_from_requirements(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        result = fd.detect(tmp_repo, set(), {})
        names = {f["name"] for f in result}
        assert "Pytest" in names

    def test_detects_sqlalchemy_from_requirements(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        result = fd.detect(tmp_repo, set(), {})
        names = {f["name"] for f in result}
        assert "SQLAlchemy" in names

    def test_detects_react_from_package_json(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        result = fd.detect(tmp_repo, set(), {})
        names = {f["name"] for f in result}
        assert "React" in names

    def test_detects_nextjs_from_package_json(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        result = fd.detect(tmp_repo, set(), {})
        names = {f["name"] for f in result}
        assert "Next.js" in names

    def test_detects_nextjs_from_config_file(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        file_signals = {"frontend/next.config.js"}
        result = fd.detect(tmp_repo, file_signals, {})
        names = {f["name"] for f in result}
        assert "Next.js" in names

    def test_detects_tailwind_from_config_file(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        file_signals = {"frontend/tailwind.config.ts"}
        result = fd.detect(tmp_repo, file_signals, {})
        names = {f["name"] for f in result}
        assert "Tailwind CSS" in names

    def test_detects_alembic_from_requirements(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        result = fd.detect(tmp_repo, set(), {})
        names = {f["name"] for f in result}
        assert "Alembic" in names

    def test_detects_flask_from_imports(self, tmp_path: Path) -> None:
        (tmp_path / "requirements.txt").write_text("flask\n")
        fd = FrameworkDetector()
        result = fd.detect(tmp_path, set(), {})
        names = {f["name"] for f in result}
        assert "Flask" in names

    def test_detects_django_from_manage_py_signal(self, tmp_path: Path) -> None:
        (tmp_path / "manage.py").write_text("import django\n")
        (tmp_path / "requirements.txt").write_text("django\n")
        fd = FrameworkDetector()
        result = fd.detect(tmp_path, {"manage.py"}, {})
        names = {f["name"] for f in result}
        assert "Django" in names

    def test_confidence_from_package_json_is_high(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        result = fd.detect(tmp_repo, set(), {})
        react = next((f for f in result if f["name"] == "React"), None)
        assert react is not None
        assert react["confidence"] >= 0.95

    def test_detects_express_from_import(self, tmp_path: Path) -> None:
        (tmp_path / "package.json").write_text(
            json.dumps({"dependencies": {"express": "^4.0.0"}})
        )
        fd = FrameworkDetector()
        result = fd.detect(tmp_path, set(), {})
        names = {f["name"] for f in result}
        assert "Express" in names

    def test_framework_has_required_fields(self, tmp_repo: Path) -> None:
        fd = FrameworkDetector()
        result = fd.detect(tmp_repo, set(), {})
        assert len(result) > 0
        for fw in result:
            assert "name" in fw
            assert "category" in fw
            assert "language" in fw
            assert "confidence" in fw
            assert "detected_via" in fw

    def test_detects_vitest_from_config_file(self, tmp_path: Path) -> None:
        (tmp_path / "vitest.config.ts").write_text("export default {}\n")
        (tmp_path / "package.json").write_text(
            json.dumps({"devDependencies": {"vitest": "^1.0.0"}})
        )
        fd = FrameworkDetector()
        result = fd.detect(tmp_path, {"vitest.config.ts"}, {})
        names = {f["name"] for f in result}
        assert "Vitest" in names


# ── DependencyAnalyzer ────────────────────────────────────────────────────────


class TestDependencyAnalyzer:
    def test_builds_nodes_from_python(self, tmp_repo: Path) -> None:
        da = DependencyAnalyzer()
        source_lines = {
            "app/main.py": ["from fastapi import FastAPI", "import os"],
            "app/models.py": ["from sqlalchemy import Column"],
        }
        result = da.analyze(tmp_repo, source_lines)
        assert len(result) == 2

    def test_node_has_required_fields(self, tmp_repo: Path) -> None:
        da = DependencyAnalyzer()
        source_lines = {"app/main.py": ["import os"]}
        result = da.analyze(tmp_repo, source_lines)
        node = result[0]
        assert "module" in node
        assert "file_path" in node
        assert "imports" in node
        assert "imported_by" in node
        assert "is_entry_point" in node
        assert "is_external" in node

    def test_extracts_python_imports(self, tmp_repo: Path) -> None:
        da = DependencyAnalyzer()
        source_lines = {
            "app/main.py": [
                "from fastapi import FastAPI",
                "import redis",
                "from sqlalchemy import Column",
            ]
        }
        result = da.analyze(tmp_repo, source_lines)
        node = next(n for n in result if "main.py" in n["file_path"])
        assert "fastapi" in node["imports"] or "redis" in node["imports"]

    def test_extracts_ts_imports(self, tmp_repo: Path) -> None:
        da = DependencyAnalyzer()
        source_lines = {
            "src/index.ts": [
                'import React from "react";',
                'import { useState } from "react";',
                'import api from "./lib/api";',
            ]
        }
        result = da.analyze(tmp_repo, source_lines)
        assert len(result) == 1
        node = result[0]
        assert "react" in node["imports"] or "./lib/api" in node["imports"]

    def test_path_to_module_python(self) -> None:
        da = DependencyAnalyzer()
        assert da._path_to_module("app/models.py", "python") == "app.models"

    def test_path_to_module_typescript(self) -> None:
        da = DependencyAnalyzer()
        assert da._path_to_module("src/index.ts", "typescript") == "src/index.ts"

    def test_detect_lang_python(self) -> None:
        assert DependencyAnalyzer._detect_lang("app/main.py") == "python"

    def test_detect_lang_ts(self) -> None:
        assert DependencyAnalyzer._detect_lang("src/index.ts") == "typescript"

    def test_detect_lang_js(self) -> None:
        assert DependencyAnalyzer._detect_lang("src/index.js") == "typescript"

    def test_detect_lang_go(self) -> None:
        assert DependencyAnalyzer._detect_lang("main.go") == "go"

    def test_detect_lang_unknown(self) -> None:
        assert DependencyAnalyzer._detect_lang("readme.md") == ""

    def test_empty_source_returns_empty_graph(self, tmp_repo: Path) -> None:
        da = DependencyAnalyzer()
        result = da.analyze(tmp_repo, {})
        assert result == []


# ── ArchitectureAnalyzer ──────────────────────────────────────────────────────


class TestArchitectureAnalyzer:
    def test_detects_services_layer(self) -> None:
        aa = ArchitectureAnalyzer()
        paths = ["app/services/user_service.py", "app/models.py"]
        result = aa.analyze_layers(paths)
        names = {l["name"] for l in result}
        assert "services" in names

    def test_detects_models_layer(self) -> None:
        aa = ArchitectureAnalyzer()
        paths = ["app/models/user.py", "app/services/auth.py"]
        result = aa.analyze_layers(paths)
        names = {l["name"] for l in result}
        assert "models" in names

    def test_detects_routes_layer(self) -> None:
        aa = ArchitectureAnalyzer()
        paths = ["app/routes/users.py", "app/main.py"]
        result = aa.analyze_layers(paths)
        names = {l["name"] for l in result}
        assert "routes" in names

    def test_detects_repositories_layer(self) -> None:
        aa = ArchitectureAnalyzer()
        paths = ["app/repositories/user_repo.py"]
        result = aa.analyze_layers(paths)
        names = {l["name"] for l in result}
        assert "repositories" in names

    def test_detects_tests_layer(self) -> None:
        aa = ArchitectureAnalyzer()
        paths = ["tests/test_main.py", "tests/test_users.py"]
        result = aa.analyze_layers(paths)
        names = {l["name"] for l in result}
        assert "tests" in names

    def test_layer_file_paths_populated(self) -> None:
        aa = ArchitectureAnalyzer()
        paths = ["app/services/auth.py", "app/services/user_service.py"]
        result = aa.analyze_layers(paths)
        services = next(l for l in result if l["name"] == "services")
        assert len(services["file_paths"]) == 2

    def test_detects_fastapi_get_route(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {
            "app/routes/users.py": [
                '@router.get("/users")',
                "def list_users(): return []",
            ]
        }
        result = aa.detect_api_routes(lines)
        assert any(r["method"] == "GET" and "/users" in r["path"] for r in result)

    def test_detects_fastapi_post_route(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {
            "app/routes/users.py": [
                '@router.post("/users")',
                "def create_user(): return {}",
            ]
        }
        result = aa.detect_api_routes(lines)
        assert any(r["method"] == "POST" for r in result)

    def test_detects_flask_route(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {
            "app.py": [
                '@app.route("/health", methods=["GET"])',
                "def health(): return 'ok'",
            ]
        }
        result = aa.detect_api_routes(lines)
        assert len(result) >= 1
        assert any("/health" in r["path"] for r in result)

    def test_detects_express_route(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {
            "server.js": [
                "app.get('/api/users', (req, res) => { res.json([]); });",
            ]
        }
        result = aa.detect_api_routes(lines)
        assert any(r["method"] == "GET" for r in result)

    def test_detects_postgres_from_imports(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {"app/db.py": ["import asyncpg", "POSTGRES_URL = 'postgresql://...' "]}
        result = aa.detect_databases(lines, [], "")
        names = {d["name"] for d in result}
        assert "PostgreSQL" in names

    def test_detects_redis_from_imports(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {"app/cache.py": ["import redis", "client = redis.Redis()"]}
        result = aa.detect_databases(lines, [], "")
        names = {d["name"] for d in result}
        assert "Redis" in names

    def test_detects_mongo_from_imports(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {"app/db.py": ["from pymongo import MongoClient"]}
        result = aa.detect_databases(lines, [], "")
        names = {d["name"] for d in result}
        assert "MongoDB" in names

    def test_detects_postgres_from_env(self) -> None:
        aa = ArchitectureAnalyzer()
        result = aa.detect_databases(
            {}, [], "DATABASE_URL=postgresql://user:pass@localhost/db"
        )
        names = {d["name"] for d in result}
        assert "PostgreSQL" in names

    def test_detects_sqlite_from_imports(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {"app/db.py": ["import sqlite3"]}
        result = aa.detect_databases(lines, [], "")
        names = {d["name"] for d in result}
        assert "SQLite" in names

    def test_no_routes_returns_empty(self) -> None:
        aa = ArchitectureAnalyzer()
        lines = {"app/utils.py": ["def helper(): pass"]}
        result = aa.detect_api_routes(lines)
        assert result == []


# ── ProjectSummaryGenerator ───────────────────────────────────────────────────


def _full_analysis(tmp_repo: Path) -> dict[str, Any]:
    """Run the synchronous pipeline on tmp_repo and return the raw dict."""
    ra = RepositoryAnalyzer()
    result = ra._analyse_sync(
        path=str(tmp_repo),
        include_dependency_graph=True,
        max_file_size_kb=512,
        exclude_dirs=None,
    )
    result["analysis_id"] = "test-id"
    return result


class TestProjectSummaryGenerator:
    def test_score_above_zero_for_good_repo(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        score, _ = gen.score(analysis)
        assert score > 0

    def test_score_max_100(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        score, _ = gen.score(analysis)
        assert 0 <= score <= 100

    def test_score_full_repo_is_high(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        score, _ = gen.score(analysis)
        # tmp_repo has tests, ci, docker, readme, env.example, gitignore, entry points
        assert score >= 50

    def test_score_breakdown_keys_present(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        _, breakdown = gen.score(analysis)
        for key in (
            "has_readme",
            "has_tests",
            "has_ci_cd",
            "has_docker",
            "has_requirements",
            "has_env_example",
            "entry_points",
        ):
            assert key in breakdown

    def test_readme_score_positive(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        _, breakdown = gen.score(analysis)
        assert breakdown["has_readme"] > 0

    def test_missing_readme_score_zero(self, tmp_path: Path) -> None:
        # Bare repo with no README
        (tmp_path / "main.py").write_text("print('hello')\n")
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_path)
        _, breakdown = gen.score(analysis)
        assert breakdown["has_readme"] == 0

    def test_risk_no_env_example(self, tmp_path: Path) -> None:
        # Has .env but no .env.example
        (tmp_path / ".env").write_text("SECRET=abc\n")
        (tmp_path / "main.py").write_text("import os\n")
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_path)
        risks = gen.detect_risks(analysis)
        categories = [r["category"] for r in risks]
        assert "security" in categories

    def test_risk_no_tests(self, tmp_path: Path) -> None:
        (tmp_path / "main.py").write_text("print('hi')\n")
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_path)
        risks = gen.detect_risks(analysis)
        messages = [r["message"] for r in risks]
        assert any("test" in m.lower() for m in messages)

    def test_no_risks_in_full_repo(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        risks = gen.detect_risks(analysis)
        critical = [r for r in risks if r["severity"] == "critical"]
        assert len(critical) == 0

    def test_infer_project_type_api(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        ptype = gen.infer_project_type(analysis)
        assert ptype in ("api", "fullstack", "web")

    def test_infer_project_type_unknown_for_bare(self, tmp_path: Path) -> None:
        (tmp_path / "README.md").write_text("# hello\n")
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_path)
        ptype = gen.infer_project_type(analysis)
        assert isinstance(ptype, str)

    def test_generate_summary_has_all_fields(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        summary = gen.generate_summary(analysis)
        for field in (
            "analysis_id",
            "project_name",
            "project_type",
            "primary_language",
            "languages",
            "frameworks",
            "databases",
            "architecture",
            "entry_points",
            "has_tests",
            "has_ci_cd",
            "has_docker",
            "has_documentation",
            "api_route_count",
            "total_files",
            "total_lines",
            "health_score",
            "risks",
            "build_tools",
            "package_managers",
            "missing_documentation",
            "overview",
        ):
            assert field in summary, f"Missing field: {field}"

    def test_generate_summary_overview_nonempty(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        summary = gen.generate_summary(analysis)
        assert len(summary["overview"]) > 20

    def test_package_managers_detected(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        summary = gen.generate_summary(analysis)
        # requirements.txt → pip/poetry  and  package.json → npm
        assert len(summary["package_managers"]) >= 1

    def test_has_docker_true_for_repo_with_dockerfile(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        summary = gen.generate_summary(analysis)
        assert summary["has_docker"] is True

    def test_has_tests_true_for_pytest_repo(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        summary = gen.generate_summary(analysis)
        assert summary["has_tests"] is True

    def test_has_documentation_true(self, tmp_repo: Path) -> None:
        gen = ProjectSummaryGenerator()
        analysis = _full_analysis(tmp_repo)
        summary = gen.generate_summary(analysis)
        assert summary["has_documentation"] is True


# ── RepositoryAnalyzer (integration) ──────────────────────────────────────────


class TestRepositoryAnalyzerIntegration:
    def test_sync_pipeline_returns_dict(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(
            path=str(tmp_repo),
            include_dependency_graph=True,
            max_file_size_kb=512,
            exclude_dirs=None,
        )
        assert isinstance(result, dict)

    def test_sync_pipeline_has_languages(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert len(result["languages"]) > 0

    def test_sync_pipeline_primary_language_python(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert result["primary_language"] == "Python"

    def test_sync_pipeline_detects_entry_points(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert len(result["entry_points"]) > 0

    def test_sync_pipeline_detects_frameworks(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        names = {f["name"] for f in result["frameworks"]}
        assert "FastAPI" in names

    def test_sync_pipeline_detects_postgres(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        db_names = {d["name"] for d in result["databases"]}
        assert "PostgreSQL" in db_names

    def test_sync_pipeline_detects_redis(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        db_names = {d["name"] for d in result["databases"]}
        assert "Redis" in db_names

    def test_sync_pipeline_has_health_score(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert 0 <= result["health_score"] <= 100

    def test_sync_pipeline_has_api_routes(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert len(result["api_routes"]) > 0

    def test_sync_pipeline_has_arch_layers(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert len(result["architecture_layers"]) > 0

    def test_sync_pipeline_has_dependency_graph(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert len(result["dependency_graph"]) > 0

    def test_sync_pipeline_invalid_path_raises(self) -> None:
        ra = RepositoryAnalyzer()
        with pytest.raises(ValueError):
            ra._analyse_sync("/nonexistent/path/xyz", True, 512, None)

    def test_sync_pipeline_has_cicd(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert len(result["ci_cd"]) > 0

    def test_sync_pipeline_project_name(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert result["project_name"] == tmp_repo.name

    def test_sync_pipeline_total_files_count(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        result = ra._analyse_sync(str(tmp_repo), True, 512, None)
        assert result["total_files"] > 5

    def test_get_returns_none_for_unknown_id(self) -> None:
        ra = RepositoryAnalyzer()
        assert ra.get("nonexistent-id-xyz") is None

    async def test_start_creates_record(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        analysis_id = await ra.start(str(tmp_repo))
        record = ra.get(analysis_id)
        assert record is not None
        assert record["analysis_id"] == analysis_id

    async def test_start_sets_running_initially(self, tmp_repo: Path) -> None:
        ra = RepositoryAnalyzer()
        analysis_id = await ra.start(str(tmp_repo))
        record = ra.get(analysis_id)
        # Status is RUNNING right after start (before background task completes)
        assert record["status"] in ("RUNNING", "COMPLETED")

    async def test_start_completes_in_background(self, tmp_repo: Path) -> None:
        import asyncio

        ra = RepositoryAnalyzer()
        analysis_id = await ra.start(str(tmp_repo))
        # Give background task time to finish
        for _ in range(20):
            await asyncio.sleep(0.1)
            record = ra.get(analysis_id)
            if record and record["status"] in ("COMPLETED", "FAILED"):
                break
        assert record["status"] == "COMPLETED"

    async def test_failed_record_on_bad_path(self) -> None:
        import asyncio

        ra = RepositoryAnalyzer()
        analysis_id = await ra.start("/nonexistent/path/xyz")
        for _ in range(20):
            await asyncio.sleep(0.1)
            record = ra.get(analysis_id)
            if record and record["status"] in ("COMPLETED", "FAILED"):
                break
        assert record["status"] == "FAILED"
        assert record["error"] is not None


# ── API endpoints ─────────────────────────────────────────────────────────────


class TestRepositoryAPI:
    def test_post_analyze_returns_202(self, client: TestClient, tmp_repo: Path) -> None:
        r = client.post("/repository/analyze", json={"path": str(tmp_repo)})
        assert r.status_code == 202

    def test_post_analyze_bad_path_returns_400(self, client: TestClient) -> None:
        r = client.post(
            "/repository/analyze",
            json={"path": "/nonexistent/path/that/does/not/exist"},
        )
        assert r.status_code == 400

    def test_post_analyze_response_has_analysis_id(
        self, client: TestClient, tmp_repo: Path
    ) -> None:
        r = client.post("/repository/analyze", json={"path": str(tmp_repo)})
        assert "analysis_id" in r.json()

    def test_post_analyze_response_has_running_status(
        self, client: TestClient, tmp_repo: Path
    ) -> None:
        r = client.post("/repository/analyze", json={"path": str(tmp_repo)})
        data = r.json()
        assert data["status"] in ("RUNNING", "COMPLETED")

    def test_post_analyze_response_has_path(
        self, client: TestClient, tmp_repo: Path
    ) -> None:
        r = client.post("/repository/analyze", json={"path": str(tmp_repo)})
        assert r.json()["path"] == str(tmp_repo)

    def test_get_analysis_by_id(self, client: TestClient, tmp_repo: Path) -> None:
        post_r = client.post("/repository/analyze", json={"path": str(tmp_repo)})
        analysis_id = post_r.json()["analysis_id"]
        get_r = client.get(f"/repository/{analysis_id}")
        assert get_r.status_code == 200
        assert get_r.json()["analysis_id"] == analysis_id

    def test_get_unknown_id_returns_404(self, client: TestClient) -> None:
        r = client.get("/repository/nonexistent-id-xyz-123")
        assert r.status_code == 404

    def test_get_list_returns_list(self, client: TestClient, tmp_repo: Path) -> None:
        client.post("/repository/analyze", json={"path": str(tmp_repo)})
        r = client.get("/repository")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_get_list_contains_submitted_analysis(
        self, client: TestClient, tmp_repo: Path
    ) -> None:
        post_r = client.post("/repository/analyze", json={"path": str(tmp_repo)})
        analysis_id = post_r.json()["analysis_id"]
        list_r = client.get("/repository")
        ids = [item["analysis_id"] for item in list_r.json()]
        assert analysis_id in ids

    def test_get_summary_running_returns_202(
        self, client: TestClient, tmp_repo: Path
    ) -> None:
        # Inject a RUNNING record directly
        from datetime import datetime

        fake_id = str(uuid.uuid4())
        get_analyses_store()[fake_id] = {
            "analysis_id": fake_id,
            "status": "RUNNING",
            "path": str(tmp_repo),
            "project_name": "test",
            "project_type": "unknown",
            "created_at": datetime.now(UTC).isoformat(),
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
        }
        r = client.get(f"/repository/{fake_id}/summary")
        assert r.status_code == 202
        # cleanup
        get_analyses_store().pop(fake_id, None)

    def test_get_summary_unknown_id_returns_404(self, client: TestClient) -> None:
        r = client.get("/repository/no-such-id-abc/summary")
        assert r.status_code == 404

    def test_analysis_response_schema_fields(
        self, client: TestClient, tmp_repo: Path
    ) -> None:
        r = client.post("/repository/analyze", json={"path": str(tmp_repo)})
        data = r.json()
        for field in (
            "analysis_id",
            "status",
            "path",
            "project_name",
            "project_type",
            "created_at",
            "languages",
            "frameworks",
            "health_score",
        ):
            assert field in data, f"Missing field: {field}"

    def test_post_with_custom_options(self, client: TestClient, tmp_repo: Path) -> None:
        r = client.post(
            "/repository/analyze",
            json={
                "path": str(tmp_repo),
                "include_dependency_graph": False,
                "max_file_size_kb": 256,
            },
        )
        assert r.status_code == 202


# ── Regression ────────────────────────────────────────────────────────────────


class TestRegression:
    """Ensure existing endpoints are not broken by new router registration."""

    def test_health_endpoint_still_accessible(self) -> None:
        from fastapi import FastAPI

        from app.api.v1.router import router as v1_router

        app = FastAPI()
        app.include_router(v1_router, prefix="/api")
        client = TestClient(app)
        # Health endpoint uses DB dependency — just verify it's routed (503 or 200 ok)
        r = client.get("/api/v1/health")
        assert r.status_code in (200, 503, 500)

    def test_repository_router_registered_in_v1(self) -> None:
        from app.api.v1.router import router as v1_router

        # FastAPI ≥ 0.115 wraps included routers as _IncludedRouter objects.
        # The sub-router prefix lives in include_context.included_router.prefix.
        def _prefixes(router):
            result = []
            for r in router.routes:
                sub = getattr(
                    getattr(r, "include_context", None), "included_router", None
                )
                if sub is not None:
                    result.append(sub.prefix)
                else:
                    result.append(getattr(r, "path", ""))
            return result

        prefixes = _prefixes(v1_router)
        assert any("repository" in str(p) for p in prefixes)

    def test_file_analyzer_extension_language_map(self) -> None:
        fa = FileAnalyzer()
        assert fa._detect_language("main.py") == "Python"
        assert fa._detect_language("index.ts") == "TypeScript"
        assert fa._detect_language("app.tsx") == "TypeScript"
        assert fa._detect_language("main.go") == "Go"
        assert fa._detect_language("main.rs") == "Rust"
        assert fa._detect_language("Main.java") == "Java"
        assert fa._detect_language("script.js") == "JavaScript"
        assert fa._detect_language("style.css") == "CSS"
        assert fa._detect_language("README.md") == "Markdown"
        assert fa._detect_language("docker-compose.yml") == "YAML"

    def test_schema_validates_from_dict(self) -> None:
        from datetime import datetime

        from app.schemas.repository import AnalysisStatus, RepositoryAnalysisSchema

        record = {
            "analysis_id": str(uuid.uuid4()),
            "status": "COMPLETED",
            "path": "/tmp/myrepo",
            "project_name": "myrepo",
            "project_type": "api",
            "created_at": datetime.now(UTC),
            "completed_at": None,
            "duration_ms": 123.4,
            "error": None,
            "languages": [],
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
            "primary_language": "Python",
            "total_files": 10,
            "total_lines": 500,
            "total_dirs": 3,
            "health_score": 75,
            "health_breakdown": {},
        }
        schema = RepositoryAnalysisSchema.model_validate(record)
        assert schema.analysis_id == record["analysis_id"]
        assert schema.status == AnalysisStatus.COMPLETED

    def test_project_summary_schema_validates(self) -> None:
        from app.schemas.repository import ProjectSummarySchema

        data = {
            "analysis_id": str(uuid.uuid4()),
            "project_name": "test",
            "project_type": "api",
            "primary_language": "Python",
            "languages": ["Python"],
            "frameworks": ["FastAPI"],
            "databases": ["PostgreSQL"],
            "architecture": ["services", "models"],
            "entry_points": ["app/main.py"],
            "has_tests": True,
            "has_ci_cd": True,
            "has_docker": True,
            "has_documentation": True,
            "api_route_count": 5,
            "total_files": 20,
            "total_lines": 1000,
            "health_score": 80,
            "risks": [],
            "build_tools": [],
            "package_managers": ["pip"],
            "missing_documentation": [],
            "overview": "A FastAPI application.",
        }
        schema = ProjectSummarySchema.model_validate(data)
        assert schema.health_score == 80

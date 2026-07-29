"""ArchitectureAnalyzer — detect architectural layers and API routes.

Identifies common software-architecture patterns by inspecting:
- Directory names (controllers/, services/, models/, etc.)
- File names (routes.py, middleware.py, repository.py, etc.)
- Import content (FastAPI @router.get, Express app.get, etc.)

Also detects database usage from imports and config file presence.

Design
------
All analysis is synchronous (called inside ``asyncio.to_thread``).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


# ── Layer detection rules ─────────────────────────────────────────────────────
# Each entry: (layer_name, [dir_patterns], [file_patterns], [path_patterns])
# Patterns are matched case-insensitively.

_LAYER_RULES: list[tuple[str, list[str], list[str], list[str]]] = [
    (
        "controllers",
        ["controller", "controllers", "handlers", "handler"],
        ["controller.py", "handler.py", "handlers.py"],
        ["/controllers/", "/handlers/"],
    ),
    (
        "routes",
        ["routes", "routers", "router"],
        ["routes.py", "router.py", "routing.py"],
        ["/routes/", "/routers/"],
    ),
    (
        "services",
        ["service", "services"],
        ["service.py", "services.py"],
        ["/services/"],
    ),
    (
        "repositories",
        ["repository", "repositories", "repo"],
        ["repository.py", "repositories.py", "repo.py"],
        ["/repositories/", "/repo/"],
    ),
    (
        "models",
        ["model", "models", "entities", "entity"],
        ["model.py", "models.py", "entities.py"],
        ["/models/", "/entities/"],
    ),
    (
        "schemas",
        ["schema", "schemas", "dto", "dtos"],
        ["schema.py", "schemas.py", "dto.py"],
        ["/schemas/", "/dto/"],
    ),
    (
        "middleware",
        ["middleware", "middlewares"],
        ["middleware.py", "middlewares.py"],
        ["/middleware/", "/middlewares/"],
    ),
    (
        "workers",
        ["worker", "workers", "task", "tasks", "jobs", "job"],
        ["worker.py", "workers.py", "tasks.py", "jobs.py", "celery.py"],
        ["/workers/", "/tasks/", "/jobs/"],
    ),
    (
        "utilities",
        ["util", "utils", "helper", "helpers", "lib", "libs"],
        ["utils.py", "helpers.py", "util.py", "helper.py"],
        ["/utils/", "/helpers/", "/lib/", "/libs/"],
    ),
    (
        "config",
        ["config", "configuration", "settings"],
        ["config.py", "settings.py", "configuration.py"],
        ["/config/", "/settings/"],
    ),
    (
        "migrations",
        ["migration", "migrations", "alembic/versions"],
        ["migration.py"],
        ["/migrations/", "/alembic/"],
    ),
    (
        "tests",
        ["test", "tests", "spec", "specs", "__tests__"],
        [],
        ["/tests/", "/test/", "/__tests__/", "/spec/"],
    ),
]

# ── API route detection patterns ──────────────────────────────────────────────

# (framework, method_group_regex, path_group_regex)
_ROUTE_PATTERNS: list[tuple[str, str, str]] = [
    # FastAPI / Starlette: @router.get("/path")
    (
        "FastAPI",
        r"@(?:router|app)\.(get|post|put|delete|patch|options|head)\s*\(",
        r'[\'"]([/\w{}\-_?&=]+)[\'"]',
    ),
    # Flask: @app.route("/path", methods=["GET"])
    ("Flask", r"@(?:app|blueprint|bp)\.route\s*\(", r'[\'"]([/\w{}\-_?&=]+)[\'"]'),
    # Express: app.get('/path', ...)
    (
        "Express",
        r"(?:app|router)\.(get|post|put|delete|patch)\s*\(",
        r'[\'"`]([/\w{}\-_:?&=]+)[\'"`]',
    ),
    # Django urls.py: path('route/', view)
    ("Django", r"(?:path|re_path|url)\s*\(", r'[\'"]([/\w{}\-_?&=^$*+\\().]+)[\'"]'),
]

# ── Database detection ────────────────────────────────────────────────────────

_DB_SIGNALS: list[tuple[str, str, str, list[str]]] = [
    # (db_name, db_type, detected_via_hint, [pattern_regexes_on_file_content_or_paths])
    (
        "PostgreSQL",
        "relational",
        "import/config",
        [
            r"\bpsycopg2\b",
            r"\bpg8000\b",
            r"\basyncpg\b",
            r"\bpostgres\b",
            r"POSTGRES",
            r'"dialect":\s*"postgresql"',
            r"postgresql\+",
        ],
    ),
    (
        "MySQL",
        "relational",
        "import/config",
        [r"\bmysql\b", r"\bMySQLdb\b", r"\baiomysql\b", r"mysql\+"],
    ),
    (
        "SQLite",
        "relational",
        "import/config",
        [r"\bsqlite3\b", r"sqlite:///", r'"dialect":\s*"sqlite"'],
    ),
    (
        "MongoDB",
        "document",
        "import/config",
        [
            r"\bpymongo\b",
            r"\bmotor\b",
            r"\bmongoengine\b",
            r"\bmongoose\b",
            r"mongodb://",
        ],
    ),
    (
        "Redis",
        "cache",
        "import/config",
        [r"\bredis\b", r"\baioredis\b", r"\bredis-py\b", r"redis://"],
    ),
    (
        "Elasticsearch",
        "search",
        "import/config",
        [r"\belasticsearch\b", r"\bopensearch\b"],
    ),
    ("Qdrant", "vector", "import/config", [r"\bqdrant\b"]),
    ("Pinecone", "vector", "import/config", [r"\bpinecone\b"]),
    ("Chroma", "vector", "import/config", [r"\bchromad\b", r"\bchroma\b"]),
    ("Weaviate", "vector", "import/config", [r"\bweaviate\b"]),
    ("Cassandra", "wide-column", "import/config", [r"\bcassandra\b"]),
    ("DynamoDB", "document", "import/config", [r"\bdynamodb\b"]),
    ("S3", "object-store", "import/config", [r"\bboto3\b", r"\bs3://", r"\baws_s3\b"]),
    (
        "Kafka",
        "message-queue",
        "import/config",
        [r"\bkafka\b", r"\bconfluent_kafka\b", r"\baiokafka\b"],
    ),
    (
        "RabbitMQ",
        "message-queue",
        "import/config",
        [r"\bpika\b", r"\baio-pika\b", r"\bamqp\b"],
    ),
]


class ArchitectureAnalyzer:
    """Identify architectural layers, API routes, and database usage.

    Args:
        (stateless — each ``analyze()`` call is independent)
    """

    # ── Public ────────────────────────────────────────────────────────────────

    def analyze_layers(
        self,
        file_paths: list[str],
    ) -> list[dict[str, Any]]:
        """Detect architectural layers from file and directory paths.

        Args:
            file_paths: All relative file paths in the repository.

        Returns:
            List of dicts matching :class:`~app.schemas.repository.ArchitectureLayer`.
        """
        layers: dict[str, dict[str, Any]] = {}

        for rel_path in file_paths:
            norm = rel_path.replace("\\", "/").lower()
            path_parts = norm.split("/")
            filename = path_parts[-1]

            for layer_name, dir_pats, file_pats, path_pats in _LAYER_RULES:
                matched = False
                pattern = ""

                # Dir name match
                for dp in dir_pats:
                    if dp in path_parts[:-1]:
                        matched = True
                        pattern = f"dir:{dp}"
                        break

                # File name match
                if not matched:
                    for fp in file_pats:
                        if filename == fp:
                            matched = True
                            pattern = f"file:{fp}"
                            break

                # Path pattern match
                if not matched:
                    for pp in path_pats:
                        if pp.lower() in norm:
                            matched = True
                            pattern = f"path:{pp}"
                            break

                if matched:
                    if layer_name not in layers:
                        layers[layer_name] = {
                            "name": layer_name,
                            "file_paths": [],
                            "pattern": pattern,
                        }
                    layers[layer_name]["file_paths"].append(rel_path)
                    break  # each file assigned to first matching layer

        logger.debug(
            "architecture_analyzer: layers detected",
            layers=list(layers),
        )
        return list(layers.values())

    def detect_api_routes(
        self,
        source_lines: dict[str, list[str]],
    ) -> list[dict[str, Any]]:
        """Scan source files for API route definitions.

        Args:
            source_lines: { rel_path → list[str] } from FileAnalyzer.

        Returns:
            List of dicts matching :class:`~app.schemas.repository.ApiRoute`.
        """
        routes: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()

        for rel_path, lines in source_lines.items():
            ext = Path(rel_path).suffix.lower()
            if ext not in (".py", ".js", ".ts", ".jsx", ".tsx"):
                continue

            for i, line in enumerate(lines):
                for framework, method_re, path_re in _ROUTE_PATTERNS:
                    m_method = re.search(method_re, line, re.IGNORECASE)
                    if not m_method:
                        continue
                    method_str = m_method.group(1) if m_method.lastindex else "GET"
                    # Look for the path in the same line or the next line
                    context = line
                    if i + 1 < len(lines):
                        context += " " + lines[i + 1]
                    m_path = re.search(path_re, context)
                    path_str = m_path.group(1) if m_path else "/"
                    key = (method_str.upper(), path_str, rel_path)
                    if key in seen:
                        continue
                    seen.add(key)
                    routes.append(
                        {
                            "method": method_str.upper(),
                            "path": path_str,
                            "file_path": rel_path,
                            "line_no": i + 1,
                            "framework": framework,
                        }
                    )

        logger.debug("architecture_analyzer: routes detected", count=len(routes))
        return routes

    def detect_databases(
        self,
        source_lines: dict[str, list[str]],
        config_file_paths: list[str],
        env_content: str = "",
    ) -> list[dict[str, Any]]:
        """Detect database and data-store usage.

        Args:
            source_lines:      Source file content.
            config_file_paths: Config files already detected (e.g. docker-compose).
            env_content:       Contents of .env / .env.example for URL patterns.

        Returns:
            List of dicts matching :class:`~app.schemas.repository.DatabaseInfo`.
        """
        found: dict[str, dict[str, Any]] = {}

        # Build a combined text corpus
        corpus_lines: list[str] = list(source_lines.get("", []))
        for _, lines in source_lines.items():
            corpus_lines.extend(lines[:100])  # sample first 100 lines per file
        corpus_lines.extend(env_content.splitlines())
        corpus_lines.extend(config_file_paths)
        corpus = "\n".join(corpus_lines)

        for db_name, db_type, via, patterns in _DB_SIGNALS:
            for pat in patterns:
                if re.search(pat, corpus, re.IGNORECASE):
                    found[db_name] = {
                        "name": db_name,
                        "db_type": db_type,
                        "detected_via": via,
                    }
                    break

        logger.debug("architecture_analyzer: databases detected", dbs=list(found))
        return list(found.values())

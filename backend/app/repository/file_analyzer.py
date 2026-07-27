"""FileAnalyzer — scan a repository tree and classify every source file.

Responsibilities
----------------
- Recursively walk the directory tree (respecting exclude lists).
- Detect the programming language of each file by extension.
- Count lines per file and aggregate per-language totals.
- Locate configuration files (Dockerfile, docker-compose, .env, manifests).
- Detect entry-point files by name patterns.
- Return structured results consumed by RepositoryAnalyzer.

Design
------
All I/O is synchronous (called inside ``asyncio.to_thread``).  No network
calls are made.  The class is stateless — each ``scan()`` call is independent.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

# ── Language extension maps ───────────────────────────────────────────────────

_EXT_TO_LANGUAGE: dict[str, str] = {
    # Python
    ".py": "Python", ".pyi": "Python", ".pyw": "Python",
    # TypeScript / JavaScript
    ".ts": "TypeScript", ".tsx": "TypeScript",
    ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    # Go
    ".go": "Go",
    # Rust
    ".rs": "Rust",
    # Java / Kotlin
    ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin",
    # C# / C++
    ".cs": "C#", ".cpp": "C++", ".cc": "C++", ".cxx": "C++",
    ".c": "C", ".h": "C/C++ Header", ".hpp": "C++ Header",
    # PHP
    ".php": "PHP",
    # Ruby
    ".rb": "Ruby", ".rake": "Ruby",
    # Swift
    ".swift": "Swift",
    # Shell
    ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell",
    # YAML / TOML / JSON
    ".yaml": "YAML", ".yml": "YAML",
    ".toml": "TOML", ".json": "JSON",
    # HTML / CSS
    ".html": "HTML", ".htm": "HTML",
    ".css": "CSS", ".scss": "CSS", ".sass": "CSS", ".less": "CSS",
    # SQL
    ".sql": "SQL",
    # Markdown / docs
    ".md": "Markdown", ".mdx": "Markdown", ".rst": "reStructuredText",
    # Docker
    ".dockerfile": "Dockerfile",
}

# Files matched by exact name (case-insensitive)
_NAME_TO_LANGUAGE: dict[str, str] = {
    "dockerfile": "Dockerfile",
    "makefile": "Makefile",
    "rakefile": "Ruby",
    "gemfile": "Ruby",
    "podfile": "Ruby",
    "fastfile": "Ruby",
    "appfile": "Ruby",
    "cartfile": "Swift",
}

# ── Config file detection ─────────────────────────────────────────────────────

# name_pattern → config_type
_CONFIG_PATTERNS: list[tuple[str, str]] = [
    # Docker
    ("dockerfile",                "dockerfile"),
    ("docker-compose.yml",        "docker-compose"),
    ("docker-compose.yaml",       "docker-compose"),
    ("docker-compose.*.yml",      "docker-compose"),
    ("docker-compose.*.yaml",     "docker-compose"),
    # Python
    ("requirements.txt",          "requirements"),
    ("requirements*.txt",         "requirements"),
    ("pyproject.toml",            "pyproject"),
    ("setup.py",                  "setup-py"),
    ("setup.cfg",                 "setup-cfg"),
    ("Pipfile",                   "pipfile"),
    ("Pipfile.lock",              "pipfile-lock"),
    ("poetry.lock",               "poetry-lock"),
    # Node
    ("package.json",              "package-json"),
    ("package-lock.json",         "npm-lock"),
    ("yarn.lock",                 "yarn-lock"),
    ("pnpm-lock.yaml",            "pnpm-lock"),
    (".npmrc",                    "npmrc"),
    # Rust
    ("Cargo.toml",                "cargo-toml"),
    ("Cargo.lock",                "cargo-lock"),
    # Go
    ("go.mod",                    "go-mod"),
    ("go.sum",                    "go-sum"),
    # Java / Kotlin
    ("pom.xml",                   "maven-pom"),
    ("build.gradle",              "gradle"),
    ("build.gradle.kts",          "gradle"),
    ("settings.gradle",           "gradle"),
    # Ruby
    ("Gemfile",                   "gemfile"),
    ("Gemfile.lock",              "gemfile-lock"),
    # Env / secrets
    (".env",                      "dotenv"),
    (".env.example",              "dotenv-example"),
    (".env.local",                "dotenv"),
    (".env.development",          "dotenv"),
    (".env.production",           "dotenv"),
    # CI/CD
    (".travis.yml",               "travis-ci"),
    ("circle.yml",                "circleci"),
    (".circleci/config.yml",      "circleci"),
    ("Jenkinsfile",               "jenkins"),
    ("azure-pipelines.yml",       "azure-pipelines"),
    ("bitbucket-pipelines.yml",   "bitbucket"),
    # Infra
    ("terraform.tf",              "terraform"),
    ("main.tf",                   "terraform"),
    ("ansible.cfg",               "ansible"),
    ("Vagrantfile",               "vagrant"),
    # Linting / formatting
    (".eslintrc",                 "eslint"),
    (".eslintrc.js",              "eslint"),
    (".eslintrc.json",            "eslint"),
    (".prettierrc",               "prettier"),
    ("prettier.config.js",        "prettier"),
    (".flake8",                   "flake8"),
    ("mypy.ini",                  "mypy"),
    (".mypy.ini",                 "mypy"),
    ("pylintrc",                  "pylint"),
    (".pylintrc",                 "pylint"),
    # Test
    ("pytest.ini",                "pytest"),
    ("jest.config.js",            "jest"),
    ("jest.config.ts",            "jest"),
    ("vitest.config.ts",          "vitest"),
    # TypeScript
    ("tsconfig.json",             "tsconfig"),
    ("tsconfig.*.json",           "tsconfig"),
    # Next.js / React
    ("next.config.js",            "next-config"),
    ("next.config.ts",            "next-config"),
    ("next.config.mjs",           "next-config"),
    ("vite.config.ts",            "vite-config"),
    ("vite.config.js",            "vite-config"),
    # Misc
    ("Makefile",                  "makefile"),
    ("makefile",                  "makefile"),
    (".gitignore",                "gitignore"),
    (".dockerignore",             "dockerignore"),
    ("alembic.ini",               "alembic"),
    ("nginx.conf",                "nginx"),
]

# ── Entry point detection ─────────────────────────────────────────────────────

# (filename_pattern, entry_type, framework_hint)
_ENTRY_POINT_PATTERNS: list[tuple[str, str, str]] = [
    # Python
    ("main.py",        "main",    ""),
    ("app.py",         "app",     ""),
    ("run.py",         "run",     ""),
    ("manage.py",      "manage",  "Django"),
    ("wsgi.py",        "wsgi",    "Django/WSGI"),
    ("asgi.py",        "asgi",    "ASGI"),
    ("server.py",      "server",  ""),
    ("cli.py",         "cli",     ""),
    # Node / TS
    ("index.ts",       "index",   ""),
    ("index.js",       "index",   ""),
    ("server.ts",      "server",  ""),
    ("server.js",      "server",  ""),
    ("main.ts",        "main",    ""),
    ("main.js",        "main",    ""),
    ("app.ts",         "app",     ""),
    ("app.js",         "app",     ""),
    # Next.js
    ("_app.tsx",       "next-app", "Next.js"),
    ("_app.ts",        "next-app", "Next.js"),
    ("layout.tsx",     "next-layout", "Next.js"),
    ("page.tsx",       "next-page", "Next.js"),
    # Go
    ("main.go",        "main",    "Go"),
    # Rust
    ("main.rs",        "main",    "Rust"),
    # Java
    ("Main.java",      "main",    "Java"),
    ("Application.java", "main", "Spring Boot"),
]

# GitHub Actions detection
_GH_ACTIONS_DIR = ".github/workflows"


@dataclass
class FileInfo:
    """Metadata for a single scanned source file."""

    path: str             # relative path from repo root
    absolute_path: str
    language: str
    line_count: int
    size_bytes: int
    is_entry_point: bool = False
    entry_type: str = ""
    framework_hint: str = ""


@dataclass
class ConfigFileResult:
    file_path: str
    config_type: str


@dataclass
class ScanResult:
    """Aggregated result of a full repository scan."""

    files: list[FileInfo] = field(default_factory=list)
    config_files: list[ConfigFileResult] = field(default_factory=list)
    ci_cd_files: list[ConfigFileResult] = field(default_factory=list)
    gh_actions_files: list[str] = field(default_factory=list)
    total_dirs: int = 0
    # language → {"file_count", "line_count", "extensions"}
    language_stats: dict[str, dict[str, Any]] = field(default_factory=dict)


class FileAnalyzer:
    """Recursively scan a repository and classify every source file.

    Args:
        max_file_size_kb: Skip file content analysis for files larger than
                          this threshold.  Default 512 KB.
        exclude_dirs:     Directory names to skip entirely.
    """

    def __init__(
        self,
        max_file_size_kb: int = 512,
        exclude_dirs: list[str] | None = None,
    ) -> None:
        self._max_bytes = max_file_size_kb * 1024
        self._exclude_dirs: set[str] = set(
            exclude_dirs
            or [".git", "node_modules", "__pycache__", ".venv", "venv",
                "dist", "build", ".next", "target", "vendor", ".cache",
                ".idea", ".vscode", "coverage", ".pytest_cache"]
        )

    # ── Public ────────────────────────────────────────────────────────────────

    def scan(self, root: str | Path) -> ScanResult:
        """Recursively scan *root* and return a :class:`ScanResult`.

        Args:
            root: Absolute path to the repository root.

        Returns:
            Fully populated :class:`ScanResult`.
        """
        root = Path(root).resolve()
        if not root.is_dir():
            raise ValueError(f"Repository path is not a directory: {root}")

        result = ScanResult()
        lang_stats: dict[str, dict[str, Any]] = {}

        for dirpath, dirnames, filenames in os.walk(root):
            # Prune excluded dirs in-place (os.walk respects this)
            dirnames[:] = [
                d for d in dirnames
                if d not in self._exclude_dirs and not d.startswith(".")
                   or d == ".github"  # keep .github for CI/CD detection
            ]
            result.total_dirs += 1
            rel_dir = os.path.relpath(dirpath, root)

            for filename in filenames:
                abs_path = os.path.join(dirpath, filename)
                rel_path = os.path.join(rel_dir, filename)
                if rel_path.startswith("./"):
                    rel_path = rel_path[2:]

                # Config file check
                cfg = self._match_config(filename, rel_path)
                if cfg:
                    if cfg.config_type in ("travis-ci", "circleci", "jenkins",
                                           "azure-pipelines", "bitbucket"):
                        result.ci_cd_files.append(cfg)
                    else:
                        result.config_files.append(cfg)

                # GitHub Actions
                if _GH_ACTIONS_DIR in rel_path.replace("\\", "/") and filename.endswith((".yml", ".yaml")):
                    result.gh_actions_files.append(rel_path)
                    result.ci_cd_files.append(ConfigFileResult(rel_path, "github-actions"))

                # Language detection
                language = self._detect_language(filename)
                if not language:
                    continue

                # Line count
                try:
                    stat = os.stat(abs_path)
                    size = stat.st_size
                    if size > self._max_bytes:
                        lines = 0
                    else:
                        lines = self._count_lines(abs_path)
                except OSError:
                    continue

                # Entry-point detection
                is_entry, entry_type, fw_hint = self._match_entry_point(
                    filename, rel_path
                )

                finfo = FileInfo(
                    path=rel_path,
                    absolute_path=abs_path,
                    language=language,
                    line_count=lines,
                    size_bytes=size,
                    is_entry_point=is_entry,
                    entry_type=entry_type,
                    framework_hint=fw_hint,
                )
                result.files.append(finfo)

                # Accumulate language stats
                ext = Path(filename).suffix.lower()
                if language not in lang_stats:
                    lang_stats[language] = {
                        "file_count": 0,
                        "line_count": 0,
                        "extensions": set(),
                    }
                lang_stats[language]["file_count"] += 1
                lang_stats[language]["line_count"] += lines
                lang_stats[language]["extensions"].add(ext)

        result.language_stats = {
            lang: {**stats, "extensions": sorted(stats["extensions"])}
            for lang, stats in lang_stats.items()
        }
        logger.debug(
            "file_analyzer: scan complete",
            root=str(root),
            files=len(result.files),
            languages=list(lang_stats),
        )
        return result

    # ── Private helpers ───────────────────────────────────────────────────────

    def _detect_language(self, filename: str) -> str:
        """Return the language for *filename*, or '' if not recognised."""
        lower = filename.lower()
        # Exact-name matches first
        lang = _NAME_TO_LANGUAGE.get(lower, "")
        if lang:
            return lang
        # Extension match
        ext = Path(filename).suffix.lower()
        return _EXT_TO_LANGUAGE.get(ext, "")

    @staticmethod
    def _count_lines(path: str) -> int:
        """Count non-empty lines in a file; return 0 on read error."""
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                return sum(1 for line in fh if line.strip())
        except OSError:
            return 0

    @staticmethod
    def _match_config(filename: str, rel_path: str) -> ConfigFileResult | None:
        """Return a ConfigFileResult if the file matches a known config pattern."""
        lower_name = filename.lower()
        lower_path = rel_path.replace("\\", "/").lower()

        for pattern, cfg_type in _CONFIG_PATTERNS:
            p_lower = pattern.lower()
            # Exact name match
            if lower_name == p_lower:
                return ConfigFileResult(rel_path, cfg_type)
            # Path contains pattern (handles subdirs like .circleci/config.yml)
            if "/" in p_lower and p_lower in lower_path:
                return ConfigFileResult(rel_path, cfg_type)
            # Glob-like: pattern with * suffix
            if p_lower.endswith("*"):
                prefix = p_lower[:-1]
                if lower_name.startswith(prefix):
                    return ConfigFileResult(rel_path, cfg_type)
            # Glob-like: pattern with * inside (e.g. requirements*.txt)
            if "*" in p_lower and not p_lower.endswith("*"):
                regex = re.escape(p_lower).replace(r"\*", ".*")
                if re.fullmatch(regex, lower_name):
                    return ConfigFileResult(rel_path, cfg_type)
        return None

    @staticmethod
    def _match_entry_point(
        filename: str, rel_path: str
    ) -> tuple[bool, str, str]:
        """Return (is_entry, entry_type, framework_hint) for a file."""
        lower = filename.lower()
        for pattern, entry_type, fw_hint in _ENTRY_POINT_PATTERNS:
            if lower == pattern.lower():
                return True, entry_type, fw_hint
        # src/main.* pattern
        norm = rel_path.replace("\\", "/").lower()
        if re.search(r"\bsrc/main\.[a-z]+$", norm):
            return True, "main", ""
        return False, "", ""

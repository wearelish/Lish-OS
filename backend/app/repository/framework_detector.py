"""FrameworkDetector — identify frameworks, ORMs, and platforms from file content.

Strategy
--------
1. Check package manifests (package.json, requirements.txt, pyproject.toml,
   Cargo.toml, go.mod, pom.xml, build.gradle) for known dependency names.
2. Scan import statements in source files for framework-specific patterns.
3. Detect structural signals (e.g. next.config.js → Next.js, manage.py → Django).

All detection is deterministic and requires no network access.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


# ── Detection rules ───────────────────────────────────────────────────────────
# Each entry: (framework_name, category, language, [signal_patterns])
# signal_patterns are regexes matched against:
#   - package.json "dependencies" / "devDependencies" keys
#   - requirements.txt / pyproject.toml package names
#   - import statements in source files
#   - presence of specific files


@dataclass
class _FrameworkRule:
    name: str
    category: str  # web, orm, testing, ci, bundler, runtime, etc.
    language: str
    pkg_patterns: list[str] = field(default_factory=list)  # regex on dep name
    import_patterns: list[str] = field(default_factory=list)  # regex on import line
    file_signals: list[str] = field(default_factory=list)  # filename substrings


_RULES: list[_FrameworkRule] = [
    # ── Python web ────────────────────────────────────────────────────────────
    _FrameworkRule(
        "FastAPI",
        "web",
        "Python",
        pkg_patterns=["^fastapi$"],
        import_patterns=[r"\bfrom fastapi\b", r"\bimport fastapi\b"],
    ),
    _FrameworkRule(
        "Flask",
        "web",
        "Python",
        pkg_patterns=["^flask$"],
        import_patterns=[r"\bfrom flask\b", r"\bimport flask\b"],
    ),
    _FrameworkRule(
        "Django",
        "web",
        "Python",
        pkg_patterns=["^django$"],
        import_patterns=[r"\bfrom django\b", r"\bimport django\b"],
        file_signals=["manage.py", "settings.py", "urls.py"],
    ),
    _FrameworkRule(
        "Starlette",
        "web",
        "Python",
        pkg_patterns=["^starlette$"],
        import_patterns=[r"\bfrom starlette\b"],
    ),
    _FrameworkRule(
        "Tornado",
        "web",
        "Python",
        pkg_patterns=["^tornado$"],
        import_patterns=[r"\bimport tornado\b"],
    ),
    _FrameworkRule(
        "Litestar",
        "web",
        "Python",
        pkg_patterns=["^litestar$"],
        import_patterns=[r"\bfrom litestar\b"],
    ),
    # ── Python ORM / DB ───────────────────────────────────────────────────────
    _FrameworkRule(
        "SQLAlchemy",
        "orm",
        "Python",
        pkg_patterns=["^sqlalchemy$", "^sqlmodel$"],
        import_patterns=[r"\bfrom sqlalchemy\b", r"\bimport sqlalchemy\b"],
    ),
    _FrameworkRule(
        "Alembic",
        "migration",
        "Python",
        pkg_patterns=["^alembic$"],
        file_signals=["alembic.ini"],
    ),
    _FrameworkRule("Tortoise ORM", "orm", "Python", pkg_patterns=["^tortoise-orm$"]),
    _FrameworkRule("Peewee", "orm", "Python", pkg_patterns=["^peewee$"]),
    _FrameworkRule(
        "Pydantic",
        "validation",
        "Python",
        pkg_patterns=["^pydantic$"],
        import_patterns=[r"\bfrom pydantic\b"],
    ),
    _FrameworkRule(
        "Celery",
        "worker",
        "Python",
        pkg_patterns=["^celery$"],
        import_patterns=[r"\bfrom celery\b"],
    ),
    _FrameworkRule("Dramatiq", "worker", "Python", pkg_patterns=["^dramatiq$"]),
    _FrameworkRule(
        "Ruff",
        "linting",
        "Python",
        pkg_patterns=["^ruff$"],
        file_signals=["ruff.toml", "ruff.ini"],
    ),
    _FrameworkRule(
        "Pytest",
        "testing",
        "Python",
        pkg_patterns=["^pytest$", "^pytest-", "^anyio$"],
        file_signals=["pytest.ini", "conftest.py"],
    ),
    _FrameworkRule("Uvicorn", "runtime", "Python", pkg_patterns=["^uvicorn$"]),
    _FrameworkRule("Gunicorn", "runtime", "Python", pkg_patterns=["^gunicorn$"]),
    # ── JavaScript / TypeScript web ───────────────────────────────────────────
    _FrameworkRule(
        "React",
        "web",
        "TypeScript",
        pkg_patterns=[r"^react$"],
        import_patterns=[r"\bfrom ['\"]react['\"]", r"\brequire\(['\"]react['\"]\)"],
    ),
    _FrameworkRule(
        "Next.js",
        "web",
        "TypeScript",
        pkg_patterns=[r"^next$"],
        file_signals=["next.config.js", "next.config.ts", "next.config.mjs"],
    ),
    _FrameworkRule(
        "Vue",
        "web",
        "JavaScript",
        pkg_patterns=[r"^vue$"],
        import_patterns=[r"\bfrom ['\"]vue['\"]"],
    ),
    _FrameworkRule("Angular", "web", "TypeScript", pkg_patterns=[r"^@angular/core$"]),
    _FrameworkRule("Svelte", "web", "JavaScript", pkg_patterns=[r"^svelte$"]),
    _FrameworkRule("Solid", "web", "JavaScript", pkg_patterns=[r"^solid-js$"]),
    _FrameworkRule("Nuxt", "web", "JavaScript", pkg_patterns=[r"^nuxt$"]),
    _FrameworkRule("Remix", "web", "TypeScript", pkg_patterns=[r"^@remix-run/"]),
    _FrameworkRule("Astro", "web", "TypeScript", pkg_patterns=[r"^astro$"]),
    # ── Node.js backend ───────────────────────────────────────────────────────
    _FrameworkRule(
        "Express",
        "web",
        "JavaScript",
        pkg_patterns=[r"^express$"],
        import_patterns=[
            r"\brequire\(['\"]express['\"]\)",
            r"\bfrom ['\"]express['\"]",
        ],
    ),
    _FrameworkRule("Fastify", "web", "JavaScript", pkg_patterns=[r"^fastify$"]),
    _FrameworkRule("NestJS", "web", "TypeScript", pkg_patterns=[r"^@nestjs/core$"]),
    _FrameworkRule("Hono", "web", "TypeScript", pkg_patterns=[r"^hono$"]),
    _FrameworkRule("Koa", "web", "JavaScript", pkg_patterns=[r"^koa$"]),
    # ── Node.js ORM / DB ─────────────────────────────────────────────────────
    _FrameworkRule(
        "Prisma",
        "orm",
        "TypeScript",
        pkg_patterns=[r"^@prisma/client$"],
        file_signals=["schema.prisma"],
    ),
    _FrameworkRule("TypeORM", "orm", "TypeScript", pkg_patterns=[r"^typeorm$"]),
    _FrameworkRule("Drizzle", "orm", "TypeScript", pkg_patterns=[r"^drizzle-orm$"]),
    _FrameworkRule("Mongoose", "orm", "JavaScript", pkg_patterns=[r"^mongoose$"]),
    _FrameworkRule("Sequelize", "orm", "JavaScript", pkg_patterns=[r"^sequelize$"]),
    # ── Node.js testing ───────────────────────────────────────────────────────
    _FrameworkRule(
        "Jest",
        "testing",
        "JavaScript",
        pkg_patterns=[r"^jest$", r"^@jest/core$", r"^ts-jest$"],
        file_signals=["jest.config.js", "jest.config.ts"],
    ),
    _FrameworkRule(
        "Vitest",
        "testing",
        "TypeScript",
        pkg_patterns=[r"^vitest$"],
        file_signals=["vitest.config.ts"],
    ),
    _FrameworkRule(
        "Playwright",
        "testing",
        "TypeScript",
        pkg_patterns=[r"^@playwright/test$", r"^playwright$"],
    ),
    _FrameworkRule("Cypress", "testing", "JavaScript", pkg_patterns=[r"^cypress$"]),
    # ── Build tooling ─────────────────────────────────────────────────────────
    _FrameworkRule(
        "Vite",
        "bundler",
        "TypeScript",
        pkg_patterns=[r"^vite$"],
        file_signals=["vite.config.ts", "vite.config.js"],
    ),
    _FrameworkRule(
        "Webpack",
        "bundler",
        "JavaScript",
        pkg_patterns=[r"^webpack$"],
        file_signals=["webpack.config.js"],
    ),
    _FrameworkRule("Rollup", "bundler", "JavaScript", pkg_patterns=[r"^rollup$"]),
    _FrameworkRule("esbuild", "bundler", "JavaScript", pkg_patterns=[r"^esbuild$"]),
    _FrameworkRule(
        "Turbo",
        "bundler",
        "TypeScript",
        pkg_patterns=[r"^turbo$"],
        file_signals=["turbo.json"],
    ),
    # ── Java / Kotlin ─────────────────────────────────────────────────────────
    _FrameworkRule(
        "Spring Boot",
        "web",
        "Java",
        pkg_patterns=[r"^org\.springframework\.boot"],
        import_patterns=[r"\bimport org\.springframework\b"],
    ),
    _FrameworkRule("Quarkus", "web", "Java", pkg_patterns=[r"io\.quarkus"]),
    _FrameworkRule("Micronaut", "web", "Java", pkg_patterns=[r"io\.micronaut"]),
    # ── PHP ───────────────────────────────────────────────────────────────────
    _FrameworkRule(
        "Laravel",
        "web",
        "PHP",
        pkg_patterns=[r"^laravel/framework$"],
        file_signals=["artisan"],
    ),
    _FrameworkRule("Symfony", "web", "PHP", pkg_patterns=[r"^symfony/"]),
    # ── Ruby ─────────────────────────────────────────────────────────────────
    _FrameworkRule(
        "Rails",
        "web",
        "Ruby",
        pkg_patterns=[r"^rails$"],
        file_signals=["config/routes.rb"],
    ),
    _FrameworkRule("Sinatra", "web", "Ruby", pkg_patterns=[r"^sinatra$"]),
    # ── Rust ─────────────────────────────────────────────────────────────────
    _FrameworkRule("Actix", "web", "Rust", pkg_patterns=[r"^actix-web$"]),
    _FrameworkRule("Axum", "web", "Rust", pkg_patterns=[r"^axum$"]),
    _FrameworkRule("Rocket", "web", "Rust", pkg_patterns=[r"^rocket$"]),
    # ── Go ────────────────────────────────────────────────────────────────────
    _FrameworkRule("Gin", "web", "Go", pkg_patterns=[r"github\.com/gin-gonic/gin"]),
    _FrameworkRule("Echo", "web", "Go", pkg_patterns=[r"github\.com/labstack/echo"]),
    _FrameworkRule("Fiber", "web", "Go", pkg_patterns=[r"github\.com/gofiber/fiber"]),
    # ── Styling ───────────────────────────────────────────────────────────────
    _FrameworkRule(
        "Tailwind CSS",
        "styling",
        "CSS",
        pkg_patterns=[r"^tailwindcss$"],
        file_signals=["tailwind.config.js", "tailwind.config.ts"],
    ),
    # ── Task runners ─────────────────────────────────────────────────────────
    _FrameworkRule("Make", "build", "", file_signals=["Makefile", "makefile"]),
    _FrameworkRule("Gradle", "build", "Java", file_signals=["build.gradle", "gradlew"]),
    _FrameworkRule("Maven", "build", "Java", file_signals=["pom.xml"]),
    _FrameworkRule(
        "Poetry",
        "package-manager",
        "Python",
        pkg_patterns=[r"^poetry$"],
        file_signals=["poetry.lock"],
    ),
    _FrameworkRule("PDM", "package-manager", "Python", file_signals=["pdm.lock"]),
    _FrameworkRule("uv", "package-manager", "Python", file_signals=["uv.lock"]),
]


class FrameworkDetector:
    """Detect frameworks, ORMs, testing tools, and build systems.

    Args:
        file_signal_set: Set of relative file paths found in the repo
                         (for file-based detection signals).
        source_lines:    Sample of source file lines for import scanning.
                         Dict: { rel_path → list[str] }.
    """

    def __init__(self) -> None:
        pass

    # ── Public ────────────────────────────────────────────────────────────────

    def detect(
        self,
        root: str | Path,
        file_signal_set: set[str],
        source_lines: dict[str, list[str]],
        max_file_size_kb: int = 512,
    ) -> list[dict[str, Any]]:
        """Run all detection strategies and return a list of framework dicts.

        Args:
            root:            Repository root path.
            file_signal_set: Set of all relative file paths.
            source_lines:    Sampled source lines per file.

        Returns:
            List of dicts matching :class:`~app.schemas.repository.FrameworkInfo`.
        """
        root = Path(root)
        detected: dict[str, dict[str, Any]] = {}

        # 1. File-signal detection (cheap, no content needed)
        file_names_lower = {Path(p).name.lower() for p in file_signal_set}
        all_paths_lower = {p.lower() for p in file_signal_set}

        for rule in _RULES:
            for signal in rule.file_signals:
                low = signal.lower()
                if low in file_names_lower or any(low in p for p in all_paths_lower):
                    self._add(detected, rule, signal, confidence=0.95)
                    break

        # 2. Manifest-based detection
        self._scan_package_json(root, detected, max_file_size_kb)
        self._scan_python_manifests(root, detected, max_file_size_kb)
        self._scan_rust_manifest(root, detected, max_file_size_kb)
        self._scan_go_mod(root, detected, max_file_size_kb)
        self._scan_java_manifests(root, detected, file_signal_set, max_file_size_kb)
        self._scan_ruby_gemfile(root, detected, max_file_size_kb)

        # 3. Import-statement detection
        for rel_path, lines in source_lines.items():
            for rule in _RULES:
                if rule.name in detected:
                    continue
                for pattern in rule.import_patterns:
                    if any(re.search(pattern, line) for line in lines[:200]):
                        self._add(
                            detected, rule, f"import in {rel_path}", confidence=0.8
                        )
                        break

        return list(detected.values())

    # ── Manifest scanners ─────────────────────────────────────────────────────

    def _scan_package_json(
        self,
        root: Path,
        detected: dict[str, dict[str, Any]],
        max_bytes: int,
    ) -> None:
        """Scan all package.json files found anywhere in the repository."""
        import os

        for dirpath, dirnames, filenames in os.walk(root):
            # skip heavy dirs
            dirnames[:] = [
                d
                for d in dirnames
                if d
                not in (
                    "node_modules",
                    ".git",
                    "__pycache__",
                    ".venv",
                    "dist",
                    "build",
                    ".next",
                    "vendor",
                )
            ]
            if "package.json" not in filenames:
                continue
            pkg = Path(dirpath) / "package.json"
            try:
                stat = pkg.stat()
                if stat.st_size > max_bytes * 1024:
                    continue
                data: dict[str, Any] = json.loads(
                    pkg.read_text(encoding="utf-8", errors="ignore")
                )
            except Exception:
                continue
            all_deps: set[str] = set()
            for key in ("dependencies", "devDependencies", "peerDependencies"):
                all_deps.update(data.get(key, {}).keys())
            for rule in _RULES:
                for pattern in rule.pkg_patterns:
                    if any(re.search(pattern, dep) for dep in all_deps):
                        self._add(
                            detected, rule, str(pkg.relative_to(root)), confidence=1.0
                        )
                        break

    def _scan_python_manifests(
        self,
        root: Path,
        detected: dict[str, dict[str, Any]],
        max_bytes: int,
    ) -> None:
        """Parse requirements.txt, pyproject.toml, and Pipfile."""
        lines: list[str] = []
        for fname in (
            "requirements.txt",
            "requirements-dev.txt",
            "requirements/base.txt",
            "requirements/dev.txt",
        ):
            p = root / fname
            if p.is_file():
                try:
                    lines += p.read_text(encoding="utf-8", errors="ignore").splitlines()
                except OSError:
                    pass
        # pyproject.toml [tool.poetry.dependencies] / [project.dependencies]
        pyproj = root / "pyproject.toml"
        if pyproj.is_file():
            try:
                text = pyproj.read_text(encoding="utf-8", errors="ignore")
                lines += text.splitlines()
            except OSError:
                pass

        pkg_names = {
            self._normalize_pkg(l) for l in lines if l.strip() and not l.startswith("#")
        }
        for rule in _RULES:
            if rule.language not in ("Python", ""):
                continue
            for pattern in rule.pkg_patterns:
                if any(re.search(pattern, p, re.IGNORECASE) for p in pkg_names):
                    self._add(
                        detected, rule, "requirements/pyproject.toml", confidence=1.0
                    )
                    break

    def _scan_rust_manifest(
        self,
        root: Path,
        detected: dict[str, dict[str, Any]],
        max_bytes: int,
    ) -> None:
        cargo = root / "Cargo.toml"
        if not cargo.is_file():
            return
        try:
            text = cargo.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return
        for rule in _RULES:
            if rule.language != "Rust":
                continue
            for pattern in rule.pkg_patterns:
                if re.search(pattern, text):
                    self._add(detected, rule, "Cargo.toml", confidence=1.0)
                    break

    def _scan_go_mod(
        self,
        root: Path,
        detected: dict[str, dict[str, Any]],
        max_bytes: int,
    ) -> None:
        gomod = root / "go.mod"
        if not gomod.is_file():
            return
        try:
            text = gomod.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return
        for rule in _RULES:
            if rule.language != "Go":
                continue
            for pattern in rule.pkg_patterns:
                if re.search(pattern, text):
                    self._add(detected, rule, "go.mod", confidence=1.0)
                    break

    def _scan_java_manifests(
        self,
        root: Path,
        detected: dict[str, dict[str, Any]],
        file_signal_set: set[str],
        max_bytes: int,
    ) -> None:
        # Maven pom.xml
        pom = root / "pom.xml"
        if pom.is_file():
            try:
                text = pom.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                text = ""
            for rule in _RULES:
                if rule.language not in ("Java", "Kotlin"):
                    continue
                for pattern in rule.pkg_patterns:
                    if re.search(pattern, text):
                        self._add(detected, rule, "pom.xml", confidence=1.0)
                        break
        # Gradle build.gradle
        for fname in ("build.gradle", "build.gradle.kts"):
            gradle = root / fname
            if gradle.is_file():
                try:
                    text = gradle.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for rule in _RULES:
                    if rule.language not in ("Java", "Kotlin"):
                        continue
                    for pattern in rule.pkg_patterns:
                        if re.search(pattern, text):
                            self._add(detected, rule, fname, confidence=1.0)
                            break

    def _scan_ruby_gemfile(
        self,
        root: Path,
        detected: dict[str, dict[str, Any]],
        max_bytes: int,
    ) -> None:
        gemfile = root / "Gemfile"
        if not gemfile.is_file():
            return
        try:
            text = gemfile.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return
        for rule in _RULES:
            if rule.language != "Ruby":
                continue
            for pattern in rule.pkg_patterns:
                if re.search(pattern, text):
                    self._add(detected, rule, "Gemfile", confidence=1.0)
                    break

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _normalize_pkg(line: str) -> str:
        """Strip version specifiers from a requirements line."""
        return re.split(r"[>=<!;\[\s]", line.strip())[0].lower()

    @staticmethod
    def _add(
        detected: dict[str, dict[str, Any]],
        rule: _FrameworkRule,
        detected_via: str,
        confidence: float,
    ) -> None:
        """Add or upgrade a detection entry."""
        if rule.name not in detected or detected[rule.name]["confidence"] < confidence:
            detected[rule.name] = {
                "name": rule.name,
                "category": rule.category,
                "language": rule.language,
                "confidence": confidence,
                "detected_via": detected_via,
            }

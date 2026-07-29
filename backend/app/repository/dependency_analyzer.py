"""DependencyAnalyzer — build an internal import/dependency graph.

Scans Python, TypeScript/JavaScript, and Go source files for import
statements and builds a directed graph of module → imports.

The graph is suitable for:
- Identifying highly-coupled modules
- Finding circular imports
- Highlighting external vs internal dependencies
- Producing a dependency summary for the project summary

Design
------
All analysis is synchronous (called inside ``asyncio.to_thread``).
Only relative-path / project-local file paths are stored; external
packages are flagged with ``is_external=True``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


# ── Import regexes per language ───────────────────────────────────────────────

# Python: `import foo`, `from foo import bar`, `from .foo import bar`
_PY_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([\w\.]+)\s+import|import\s+([\w\.,\s]+))",
    re.MULTILINE,
)

# TypeScript/JavaScript: `import ... from '...'`, `require('...')`
_TS_IMPORT_RE = re.compile(
    r"""(?:import\s+.*?from\s+['"]([^'"]+)['"]|require\s*\(\s*['"]([^'"]+)['"]\s*\))""",
    re.MULTILINE,
)

# Go: `import "pkg"` or `import ( "pkg" )`
_GO_IMPORT_RE = re.compile(r'"([\w\./\-]+)"')

# Python standard library modules (subset — enough for is_external heuristic)
_PY_STDLIB = frozenset(
    "os sys re json math time uuid random string io pathlib collections "
    "functools itertools dataclasses enum typing datetime abc asyncio "
    "logging warnings copy threading concurrent subprocess shutil "
    "hashlib hmac base64 urllib http email html xml csv sqlite3 "
    "unittest pytest inspect ast tokenize traceback contextlib "
    "tempfile signal platform struct socket ssl select "
    "argparse configparser textwrap pprint dis".split()
)


@dataclass
class _ImportSet:
    internal: list[str] = field(default_factory=list)
    external: list[str] = field(default_factory=list)


class DependencyAnalyzer:
    """Build an import/dependency graph from source files.

    Args:
        internal_package_root: The root package name of the project
            (e.g. ``"app"`` for Lish OS).  Imports starting with this
            prefix are treated as internal.  If ``None``, heuristics are
            used.
    """

    def __init__(self, internal_package_root: str | None = None) -> None:
        self._internal_root = internal_package_root

    # ── Public ────────────────────────────────────────────────────────────────

    def analyze(
        self,
        root: Path,
        source_lines: dict[str, list[str]],
    ) -> list[dict[str, Any]]:
        """Build a dependency graph from the scanned source lines.

        Args:
            root:         Repository root (used to resolve relative paths).
            source_lines: Dict of { rel_path → list[str] } from FileAnalyzer.

        Returns:
            List of dicts matching :class:`~app.schemas.repository.DependencyNode`.
        """
        nodes: dict[str, dict[str, Any]] = {}
        # First pass: build nodes
        for rel_path, lines in source_lines.items():
            lang = self._detect_lang(rel_path)
            if not lang:
                continue
            imp = self._extract_imports(rel_path, lines, lang)
            module_name = self._path_to_module(rel_path, lang)
            nodes[rel_path] = {
                "module": module_name,
                "file_path": rel_path,
                "imports": imp.internal + imp.external,
                "imported_by": [],
                "is_entry_point": False,
                "is_external": False,
            }

        # Second pass: fill imported_by
        for rel_path, node in nodes.items():
            for imp_module in node["imports"]:
                # Find which node this resolves to
                for other_path, other_node in nodes.items():
                    if other_node["module"] == imp_module and other_path != rel_path:
                        other_node["imported_by"].append(node["module"])

        logger.debug(
            "dependency_analyzer: graph built",
            nodes=len(nodes),
        )
        return list(nodes.values())

    # ── Private ───────────────────────────────────────────────────────────────

    @staticmethod
    def _detect_lang(rel_path: str) -> str:
        ext = Path(rel_path).suffix.lower()
        if ext == ".py":
            return "python"
        if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs"):
            return "typescript"
        if ext == ".go":
            return "go"
        return ""

    def _extract_imports(
        self, rel_path: str, lines: list[str], lang: str
    ) -> _ImportSet:
        text = "\n".join(lines)
        result = _ImportSet()
        if lang == "python":
            self._extract_py_imports(text, result, rel_path)
        elif lang == "typescript":
            self._extract_ts_imports(text, result, rel_path)
        elif lang == "go":
            self._extract_go_imports(text, result)
        return result

    def _extract_py_imports(self, text: str, result: _ImportSet, rel_path: str) -> None:
        for m in _PY_IMPORT_RE.finditer(text):
            pkg = (m.group(1) or m.group(2) or "").strip()
            if not pkg:
                continue
            # Handle `import a, b, c`
            for raw in pkg.split(","):
                top = raw.strip().split(".")[0].strip()
                if not top or top.startswith("_"):
                    continue
                if self._is_py_internal(top, rel_path):
                    result.internal.append(top)
                else:
                    result.external.append(top)

    @staticmethod
    def _extract_ts_imports(text: str, result: _ImportSet, rel_path: str) -> None:
        for m in _TS_IMPORT_RE.finditer(text):
            pkg = (m.group(1) or m.group(2) or "").strip()
            if not pkg:
                continue
            if pkg.startswith("."):
                result.internal.append(pkg)
            else:
                top = pkg.split("/")[0]
                result.external.append(top)

    @staticmethod
    def _extract_go_imports(text: str, result: _ImportSet) -> None:
        in_block = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped == "import (":
                in_block = True
                continue
            if in_block and stripped == ")":
                in_block = False
                continue
            if in_block or stripped.startswith("import "):
                for m in _GO_IMPORT_RE.finditer(line):
                    pkg = m.group(1)
                    if "/" in pkg:
                        result.external.append(
                            pkg.split("/")[0] + "/" + pkg.split("/")[1]
                        )
                    else:
                        result.external.append(pkg)

    def _is_py_internal(self, top: str, rel_path: str) -> bool:
        if top.startswith("."):
            return True
        if self._internal_root and top == self._internal_root:
            return True
        # Heuristic: if it's a stdlib module, it's neither internal nor interesting
        if top in _PY_STDLIB:
            return False
        # Otherwise, treat as external (third-party)
        return False

    @staticmethod
    def _path_to_module(rel_path: str, lang: str) -> str:
        """Convert a relative file path to a module identifier."""
        norm = rel_path.replace("\\", "/")
        if lang == "python":
            return norm.replace("/", ".").removesuffix(".py").removesuffix(".pyi")
        return norm

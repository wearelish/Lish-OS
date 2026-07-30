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
                # Enhanced fields for PHASE 1
                "circular_dependencies": [],
                "is_unused": False,
                "ownership": self._detect_ownership(rel_path),
                "dependency_depth": 0,
                "fanin": 0,
                "fanout": len(imp.internal + imp.external),
            }

        # Second pass: fill imported_by and detect relationships
        for rel_path, node in nodes.items():
            for imp_module in node["imports"]:
                # Find which node this resolves to
                for other_path, other_node in nodes.items():
                    if other_node["module"] == imp_module and other_path != rel_path:
                        other_node["imported_by"].append(node["module"])
                        other_node["fanin"] += 1

        # Third pass: detect circular dependencies and unused files
        circular_deps = self._detect_circular_dependencies(nodes)
        unused_files = self._detect_unused_files(nodes, source_lines)
        
        # Update nodes with analysis results
        for rel_path, node in nodes.items():
            if rel_path in circular_deps:
                node["circular_dependencies"] = circular_deps[rel_path]
            if rel_path in unused_files:
                node["is_unused"] = True
            node["dependency_depth"] = self._calculate_dependency_depth(node, nodes)

        logger.debug(
            "dependency_analyzer: enhanced graph built",
            nodes=len(nodes),
            circular_deps=len(circular_deps),
            unused_files=len(unused_files),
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

    def _detect_ownership(self, rel_path: str) -> str:
        """Detect likely ownership/responsibility of a file based on path patterns."""
        norm_path = rel_path.replace("\\", "/").lower()
        
        # API/Route ownership
        if any(x in norm_path for x in ["/api/", "/routes/", "/handlers/"]):
            return "api"
        
        # Core business logic
        if any(x in norm_path for x in ["/services/", "/business/", "/domain/"]):
            return "business_logic"
            
        # Data layer
        if any(x in norm_path for x in ["/models/", "/entities/", "/repositories/", "/dao/"]):
            return "data_layer"
            
        # Infrastructure
        if any(x in norm_path for x in ["/infrastructure/", "/config/", "/utils/", "/core/"]):
            return "infrastructure"
            
        # Frontend
        if any(x in norm_path for x in ["/frontend/", "/ui/", "/components/", "/pages/"]):
            return "frontend"
            
        # Testing
        if any(x in norm_path for x in ["/test", "/spec", "test_", "_test"]):
            return "testing"
            
        # Scripts and tools
        if any(x in norm_path for x in ["/scripts/", "/tools/", "/bin/"]):
            return "tooling"
            
        return "general"

    def _detect_circular_dependencies(self, nodes: dict[str, dict]) -> dict[str, list[str]]:
        """Detect circular import dependencies using DFS."""
        circular_deps = {}
        visited = set()
        rec_stack = set()
        
        def dfs(node_path: str, path: list[str]) -> bool:
            if node_path in rec_stack:
                # Found cycle - extract the cycle
                cycle_start = path.index(node_path)
                cycle = path[cycle_start:] + [node_path]
                for cycle_node in cycle[:-1]:  # Don't include the duplicate end node
                    if cycle_node not in circular_deps:
                        circular_deps[cycle_node] = []
                    circular_deps[cycle_node].extend([n for n in cycle if n != cycle_node])
                return True
                
            if node_path in visited:
                return False
                
            visited.add(node_path)
            rec_stack.add(node_path)
            
            # Check imports
            node = nodes.get(node_path, {})
            for imp_module in node.get("imports", []):
                # Find the file that provides this module
                for other_path, other_node in nodes.items():
                    if other_node.get("module") == imp_module and other_path != node_path:
                        if dfs(other_path, path + [node_path]):
                            return True
                        break
                        
            rec_stack.remove(node_path)
            return False
        
        # Run DFS from each unvisited node
        for node_path in nodes:
            if node_path not in visited:
                dfs(node_path, [])
        
        # Remove duplicates from circular dependency lists
        for path, cycles in circular_deps.items():
            circular_deps[path] = list(set(cycles))
            
        return circular_deps

    def _detect_unused_files(self, nodes: dict[str, dict], source_lines: dict[str, list[str]]) -> set[str]:
        """Detect files that are never imported and don't appear to be entry points."""
        unused = set()
        
        for rel_path, node in nodes.items():
            # Skip if it has incoming dependencies (is imported by someone)
            if node.get("imported_by"):
                continue
                
            # Skip if it looks like an entry point
            if self._looks_like_entry_point(rel_path, source_lines.get(rel_path, [])):
                continue
                
            # Skip test files (they're run by test frameworks, not imported)
            norm_path = rel_path.replace("\\", "/").lower()
            if any(x in norm_path for x in ["/test", "/spec", "test_", "_test"]):
                continue
                
            # Skip configuration and script files
            if any(norm_path.endswith(ext) for ext in [".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf"]):
                continue
                
            unused.add(rel_path)
            
        return unused

    def _looks_like_entry_point(self, rel_path: str, lines: list[str]) -> bool:
        """Check if a file looks like an application entry point."""
        # Check for common entry point patterns
        content = "\n".join(lines).lower()
        
        # Python entry points
        if 'if __name__ == "__main__"' in content:
            return True
        if any(x in content for x in ["uvicorn.run", "app.run", "fastapi.run", "flask.run"]):
            return True
            
        # TypeScript/JavaScript entry points  
        if any(x in content for x in ["express()", "app.listen", "server.listen"]):
            return True
            
        # Check filename patterns
        filename = rel_path.split("/")[-1].lower()
        if filename in ["main.py", "app.py", "server.py", "index.js", "main.js", "server.js", "index.ts", "main.ts"]:
            return True
            
        return False

    def _calculate_dependency_depth(self, node: dict, all_nodes: dict[str, dict]) -> int:
        """Calculate the maximum depth of dependencies for this node."""
        visited = set()
        
        def dfs_depth(current_module: str, depth: int) -> int:
            if current_module in visited:
                return depth
            visited.add(current_module)
            
            max_depth = depth
            # Find the node for this module
            current_node = None
            for path, n in all_nodes.items():
                if n.get("module") == current_module:
                    current_node = n
                    break
                    
            if current_node:
                for imp in current_node.get("imports", []):
                    max_depth = max(max_depth, dfs_depth(imp, depth + 1))
                    
            return max_depth
            
        return dfs_depth(node.get("module", ""), 0)

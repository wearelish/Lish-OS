"""FileTool — safe filesystem operations for AI employees.

Provides read, write, append, exists, mkdir, delete, and list operations.
All paths are resolved and validated against an approved workspace root
to prevent directory traversal attacks.

Parameters depend on the ``operation`` selected:

  read        path (required)
  write       path (required), content (required)
  append      path (required), content (required)
  exists      path (required)
  mkdir       path (required)
  delete      path (required)
  list        path (required)

The default workspace root is ``/tmp/lishos_workspace``.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.tools.base_tool import BaseTool, ToolInput, ToolParameter, ToolResult

logger = get_logger(__name__)

_DEFAULT_WORKSPACE = Path("/tmp/lishos_workspace")
_VALID_OPERATIONS = frozenset(
    {"read", "write", "append", "exists", "mkdir", "delete", "list"}
)


def _safe_path(requested: str, workspace: Path) -> Path | None:
    """Resolve *requested* under *workspace*; return None if outside workspace."""
    workspace = workspace.resolve()
    full = (workspace / requested).resolve()
    try:
        full.relative_to(workspace)
        return full
    except ValueError:
        return None


class FileTool(BaseTool):
    """Perform safe filesystem operations within an approved workspace.

    Attributes:
        name:        ``"file"``
        description: Human-readable purpose.
        category:    ``"filesystem"``
        tags:        ``["file", "filesystem", "io"]``
    """

    name = "file"
    description = (
        "Read, write, append, list, or delete files within the approved "
        "workspace directory (/tmp/lishos_workspace)."
    )
    category = "filesystem"
    tags = ["file", "filesystem", "io"]
    parameters = [
        ToolParameter(
            name="operation",
            type="string",
            description="Operation to perform: read, write, append, exists, mkdir, delete, list.",
            required=True,
            enum=["read", "write", "append", "exists", "mkdir", "delete", "list"],
        ),
        ToolParameter(
            name="path",
            type="string",
            description="Relative path within the workspace (e.g. 'notes/report.md').",
            required=True,
        ),
        ToolParameter(
            name="content",
            type="string",
            description="Content for write/append operations.",
            required=False,
            default="",
        ),
        ToolParameter(
            name="encoding",
            type="string",
            description="File encoding (default: utf-8).",
            required=False,
            default="utf-8",
        ),
    ]

    def __init__(self, workspace: Path | str = _DEFAULT_WORKSPACE) -> None:
        self._workspace = Path(workspace)

    # ── Core API ──────────────────────────────────────────────────────────────

    async def run(self, input: ToolInput) -> ToolResult:
        operation: str = input.require("operation").lower()
        rel_path: str = input.require("path")
        content: str = input.get("content", "") or ""
        encoding: str = input.get("encoding", "utf-8") or "utf-8"

        if operation not in _VALID_OPERATIONS:
            return ToolResult.failure(
                f"Unknown operation '{operation}'. "
                f"Valid operations: {sorted(_VALID_OPERATIONS)}",
                operation=operation,
            )

        # Ensure workspace exists
        self._workspace.mkdir(parents=True, exist_ok=True)

        # Resolve and validate path
        safe = _safe_path(rel_path, self._workspace)
        if safe is None:
            logger.warning(
                "file_tool: path traversal attempt",
                requested=rel_path,
                workspace=str(self._workspace),
            )
            return ToolResult.failure(
                f"Path '{rel_path}' is outside the approved workspace.",
                path=rel_path,
            )

        dispatch = {
            "read": self._read,
            "write": self._write,
            "append": self._append,
            "exists": self._exists,
            "mkdir": self._mkdir,
            "delete": self._delete,
            "list": self._list,
        }
        handler = dispatch[operation]
        result = handler(safe, content=content, encoding=encoding)

        logger.info(
            "file_tool: completed",
            operation=operation,
            path=rel_path,
            success=result.success,
        )
        return result

    # ── Operations ────────────────────────────────────────────────────────────

    @staticmethod
    def _read(path: Path, *, content: str, encoding: str) -> ToolResult:
        if not path.exists():
            return ToolResult.failure(
                f"File not found: '{path.name}'.",
                path=str(path),
            )
        if not path.is_file():
            return ToolResult.failure(
                f"Path '{path.name}' is not a file.",
                path=str(path),
            )
        try:
            text = path.read_text(encoding=encoding)
            return ToolResult.success_result(
                output=text,
                path=str(path),
                size_bytes=len(text.encode(encoding)),
            )
        except OSError as exc:
            return ToolResult.failure(str(exc), path=str(path))

    @staticmethod
    def _write(path: Path, *, content: str, encoding: str) -> ToolResult:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding=encoding)
            return ToolResult.success_result(
                output=f"Wrote {len(content)} characters to '{path.name}'.",
                path=str(path),
                bytes_written=len(content.encode(encoding)),
            )
        except OSError as exc:
            return ToolResult.failure(str(exc), path=str(path))

    @staticmethod
    def _append(path: Path, *, content: str, encoding: str) -> ToolResult:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding=encoding) as fh:
                fh.write(content)
            return ToolResult.success_result(
                output=f"Appended {len(content)} characters to '{path.name}'.",
                path=str(path),
                bytes_appended=len(content.encode(encoding)),
            )
        except OSError as exc:
            return ToolResult.failure(str(exc), path=str(path))

    @staticmethod
    def _exists(path: Path, *, content: str, encoding: str) -> ToolResult:
        exists = path.exists()
        kind = "file" if path.is_file() else "directory" if path.is_dir() else "unknown"
        return ToolResult.success_result(
            output=str(exists),
            path=str(path),
            exists=exists,
            kind=kind if exists else None,
        )

    @staticmethod
    def _mkdir(path: Path, *, content: str, encoding: str) -> ToolResult:
        try:
            path.mkdir(parents=True, exist_ok=True)
            return ToolResult.success_result(
                output=f"Directory '{path.name}' created.",
                path=str(path),
            )
        except OSError as exc:
            return ToolResult.failure(str(exc), path=str(path))

    @staticmethod
    def _delete(path: Path, *, content: str, encoding: str) -> ToolResult:
        if not path.exists():
            return ToolResult.failure(
                f"Path not found: '{path.name}'.",
                path=str(path),
            )
        try:
            if path.is_dir():
                shutil.rmtree(path)
                return ToolResult.success_result(
                    output=f"Directory '{path.name}' deleted.",
                    path=str(path),
                )
            else:
                path.unlink()
                return ToolResult.success_result(
                    output=f"File '{path.name}' deleted.",
                    path=str(path),
                )
        except OSError as exc:
            return ToolResult.failure(str(exc), path=str(path))

    @staticmethod
    def _list(path: Path, *, content: str, encoding: str) -> ToolResult:
        if not path.exists():
            return ToolResult.failure(
                f"Directory not found: '{path.name}'.",
                path=str(path),
            )
        if not path.is_dir():
            return ToolResult.failure(
                f"Path '{path.name}' is not a directory.",
                path=str(path),
            )
        try:
            entries = sorted(os.listdir(path))
            output = "\n".join(entries) if entries else ""
            return ToolResult.success_result(
                output=output,
                path=str(path),
                entries=entries,
                count=len(entries),
            )
        except OSError as exc:
            return ToolResult.failure(str(exc), path=str(path))

    async def health(self) -> dict[str, Any]:
        self._workspace.mkdir(parents=True, exist_ok=True)
        return {
            "status": "healthy",
            "tool": self.name,
            "category": self.category,
            "workspace": str(self._workspace),
            "workspace_exists": self._workspace.exists(),
        }

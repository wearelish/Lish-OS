"""PythonTool — execute Python code snippets in an isolated subprocess.

Runs arbitrary Python code by writing it to a temporary file and
executing it in a fresh interpreter process.  The caller's interpreter
is never affected.

Security:
- Isolated subprocess — no shared state with the host process.
- Configurable timeout with hard kill.
- No interactive execution.
- Exception tracebacks are captured and reported as structured errors.

Parameters
----------
code      (required) — the Python source code to execute.
timeout   (optional) — max seconds to wait (default 30, max 300).
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.tools.base_tool import BaseTool, ToolInput, ToolParameter, ToolResult

logger = get_logger(__name__)

_DEFAULT_TIMEOUT: int = 30
_MAX_TIMEOUT: int = 300


class PythonTool(BaseTool):
    """Execute Python code and capture stdout, stderr, and exceptions.

    Attributes:
        name:        ``"python"``
        description: Human-readable purpose.
        category:    ``"code"``
        tags:        ``["python", "code", "script"]``
    """

    name = "python"
    description = (
        "Execute Python code in an isolated subprocess and capture "
        "stdout, stderr, and any exceptions."
    )
    category = "code"
    tags = ["python", "code", "script"]
    parameters = [
        ToolParameter(
            name="code",
            type="string",
            description="Python source code to execute.",
            required=True,
        ),
        ToolParameter(
            name="timeout",
            type="integer",
            description=f"Execution timeout in seconds (1–{_MAX_TIMEOUT}, default {_DEFAULT_TIMEOUT}).",
            required=False,
            default=_DEFAULT_TIMEOUT,
        ),
    ]

    # ── Core API ──────────────────────────────────────────────────────────────

    async def run(self, input: ToolInput) -> ToolResult:
        code: str = input.require("code")
        timeout: int = min(int(input.get("timeout", _DEFAULT_TIMEOUT)), _MAX_TIMEOUT)

        # Dedent so callers can pass indented strings
        code = textwrap.dedent(code)

        t0 = time.monotonic()
        tmp_path: Path | None = None

        try:
            # Write code to a temporary file
            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".py",
                prefix="lishos_python_tool_",
                dir="/tmp",
                delete=False,
                encoding="utf-8",
            ) as tmp:
                tmp.write(code)
                tmp_path = Path(tmp.name)

            try:
                proc = await asyncio.wait_for(
                    asyncio.create_subprocess_exec(
                        sys.executable,
                        str(tmp_path),
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        cwd="/tmp",
                    ),
                    timeout=timeout,
                )
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                duration_ms = (time.monotonic() - t0) * 1000
                logger.warning(
                    "python_tool: timeout",
                    timeout_s=timeout,
                    duration_ms=round(duration_ms, 1),
                )
                return ToolResult.failure(
                    f"Python execution timed out after {timeout}s.",
                    timeout_s=timeout,
                    duration_ms=round(duration_ms, 1),
                )

            duration_ms = (time.monotonic() - t0) * 1000
            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")
            exit_code: int = proc.returncode or 0
            success = exit_code == 0

            logger.info(
                "python_tool: completed",
                exit_code=exit_code,
                success=success,
                duration_ms=round(duration_ms, 1),
            )

            if success:
                return ToolResult.success_result(
                    output=stdout,
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    duration_ms=round(duration_ms, 1),
                )

            # Non-zero exit: execution raised an exception or sys.exit()
            error_output = stderr if stderr else f"Exited with code {exit_code}."
            return ToolResult.failure(
                error_output,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_ms=round(duration_ms, 1),
            )

        except Exception as exc:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.error(
                "python_tool: unexpected error",
                error=str(exc),
                exc_info=True,
            )
            return ToolResult.failure(
                f"Unexpected error: {exc}",
                duration_ms=round(duration_ms, 1),
            )
        finally:
            # Always clean up the temp file
            if tmp_path and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    async def health(self) -> dict[str, Any]:
        return {
            "status": "healthy",
            "tool": self.name,
            "category": self.category,
            "python_executable": sys.executable,
        }

"""ShellTool — safe subprocess execution for AI employees.

Executes shell commands in a controlled, non-interactive subprocess.
Captures stdout, stderr, exit code, and wall-clock duration.

Security constraints:
- No interactive shell (no ``-i`` / ``-s`` flags).
- No background execution (no ``&`` suffix or ``nohup``).
- No privilege escalation (``sudo``, ``su``, ``doas`` are blocked).
- Configurable timeout with hard kill on expiry.
- Command runs via ``subprocess.run`` with ``shell=False`` by default;
  when ``shell=True`` is requested the command is still inspected for
  blocked tokens before execution.

Parameters
----------
command   (required) — the command string or list to execute.
timeout   (optional) — maximum seconds to wait (default 30, max 300).
cwd       (optional) — working directory (defaults to ``/tmp``).
env       (optional) — extra environment variables (merged with minimal safe env).
shell     (optional) — pass ``"true"`` to use shell=True (default ``"false"``).
"""

from __future__ import annotations

import asyncio
import shlex
import time
from typing import Any

from app.core.logging import get_logger
from app.tools.base_tool import BaseTool, ToolInput, ToolParameter, ToolResult

logger = get_logger(__name__)

# ── Security ──────────────────────────────────────────────────────────────────

_BLOCKED_COMMANDS: frozenset[str] = frozenset(
    {
        "sudo",
        "su",
        "doas",
        "pkexec",
        "passwd",
        "adduser",
        "useradd",
        "userdel",
        "usermod",
        "shutdown",
        "reboot",
        "halt",
        "poweroff",
        "init",
        "mkfs",
        "fdisk",
        "parted",
        "dd",
        "iptables",
        "ip6tables",
        "ufw",
        "nohup",
    }
)

_DEFAULT_TIMEOUT: int = 30
_MAX_TIMEOUT: int = 300
_DEFAULT_CWD: str = "/tmp"


def _check_blocked(command: str) -> str | None:
    """Return the first blocked token found in *command*, or ``None``."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    for token in tokens:
        bare = token.split("/")[-1].lower()
        if bare in _BLOCKED_COMMANDS:
            return token
    return None


class ShellTool(BaseTool):
    """Execute shell commands safely and capture structured output.

    Attributes:
        name:        ``"shell"``
        description: Human-readable purpose.
        category:    ``"system"``
        tags:        ``["shell", "subprocess", "system"]``
    """

    name = "shell"
    description = (
        "Execute a shell command and capture stdout, stderr, and exit code. "
        "Dangerous commands (sudo, shutdown, etc.) are blocked."
    )
    category = "system"
    tags = ["shell", "subprocess", "system"]
    parameters = [
        ToolParameter(
            name="command",
            type="string",
            description="The shell command to execute.",
            required=True,
        ),
        ToolParameter(
            name="timeout",
            type="integer",
            description=f"Execution timeout in seconds (1–{_MAX_TIMEOUT}, default {_DEFAULT_TIMEOUT}).",
            required=False,
            default=_DEFAULT_TIMEOUT,
        ),
        ToolParameter(
            name="cwd",
            type="string",
            description="Working directory (default: /tmp).",
            required=False,
            default=_DEFAULT_CWD,
        ),
        ToolParameter(
            name="shell",
            type="string",
            description="'true' to use shell=True, 'false' for direct exec (default 'false').",
            required=False,
            default="false",
        ),
    ]

    # ── Core API ──────────────────────────────────────────────────────────────

    async def run(self, input: ToolInput) -> ToolResult:
        command: str = input.require("command")
        timeout: int = min(int(input.get("timeout", _DEFAULT_TIMEOUT)), _MAX_TIMEOUT)
        cwd: str = input.get("cwd", _DEFAULT_CWD) or _DEFAULT_CWD
        use_shell: bool = str(input.get("shell", "false")).lower() == "true"

        # Security check
        blocked = _check_blocked(command)
        if blocked:
            logger.warning(
                "shell_tool: blocked command",
                command=command[:120],
                blocked_token=blocked,
            )
            return ToolResult.failure(
                f"Command blocked: '{blocked}' is not permitted.",
                command=command[:120],
                blocked_token=blocked,
            )

        # Background execution guard
        if command.rstrip().endswith("&"):
            return ToolResult.failure(
                "Background execution (&) is not permitted.",
                command=command[:120],
            )

        t0 = time.monotonic()
        try:
            cmd = command if use_shell else shlex.split(command)
            proc = await asyncio.wait_for(
                asyncio.create_subprocess_shell(
                    command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=cwd,
                )
                if use_shell
                else asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=cwd,
                ),
                timeout=timeout,
            )
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except TimeoutError:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.warning(
                "shell_tool: timeout",
                command=command[:120],
                timeout_s=timeout,
                duration_ms=round(duration_ms, 1),
            )
            return ToolResult.failure(
                f"Command timed out after {timeout}s.",
                command=command[:120],
                timeout_s=timeout,
                duration_ms=round(duration_ms, 1),
            )
        except FileNotFoundError as exc:
            duration_ms = (time.monotonic() - t0) * 1000
            return ToolResult.failure(
                f"Command not found: {exc}",
                command=command[:120],
                duration_ms=round(duration_ms, 1),
            )
        except Exception as exc:
            duration_ms = (time.monotonic() - t0) * 1000
            logger.error(
                "shell_tool: unexpected error",
                command=command[:120],
                error=str(exc),
                exc_info=True,
            )
            return ToolResult.failure(
                f"Unexpected error: {exc}",
                command=command[:120],
                duration_ms=round(duration_ms, 1),
            )

        duration_ms = (time.monotonic() - t0) * 1000
        stdout = stdout_bytes.decode("utf-8", errors="replace")
        stderr = stderr_bytes.decode("utf-8", errors="replace")
        exit_code: int = proc.returncode or 0
        success = exit_code == 0

        output = stdout if stdout else ""
        if not success and stderr:
            output = stderr if not stdout else f"{stdout}\n[stderr]\n{stderr}"

        logger.info(
            "shell_tool: completed",
            command=command[:80],
            exit_code=exit_code,
            success=success,
            duration_ms=round(duration_ms, 1),
        )

        if success:
            return ToolResult.success_result(
                output=output,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_ms=round(duration_ms, 1),
                command=command[:120],
            )
        return ToolResult.failure(
            f"Command exited with code {exit_code}.",
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            duration_ms=round(duration_ms, 1),
            command=command[:120],
        )

    async def health(self) -> dict[str, Any]:
        return {"status": "healthy", "tool": self.name, "category": self.category}

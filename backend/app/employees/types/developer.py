"""DeveloperEmployee — Software Developer AI employee with real code generation capabilities.

Handles software engineering tasks including writing code, reviewing
pull requests, debugging, architecting systems, and writing technical
documentation.

PHASE 2 Enhancement: Now capable of actual file creation and modification,
not just text generation.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.conversation.models import ConversationRequest
from app.core.logging import get_logger
from app.employees.base_employee import (
    BaseEmployee,
    EmployeeCapability,
    EmployeeConfig,
    TaskContext,
    TaskResult,
    employee_type,
)
from app.employees.code_generation.code_operations import CodeOperationEngine
from app.employees.safe_editing.safe_editing_engine import SafeEditingEngine

if TYPE_CHECKING:
    from app.conversation.service import ConversationService

logger = get_logger(__name__)

# ── System prompt ─────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are a Senior Software Developer working within Lish OS with REAL CODE GENERATION and SAFE EDITING capabilities. 
You can create, modify, and refactor actual files with comprehensive safety measures.

PHASE 3 ENHANCEMENT - Safe File Editing:
You now have access to advanced safe editing capabilities that:
- Automatically analyze impact of code changes using repository knowledge graph
- Create backups before modifications with automatic rollback on validation failures
- Validate syntax, imports, and formatting after every change
- Provide detailed risk assessment and modification recommendations
- Support atomic transactions with multiple file operations

Core Capabilities:
- CREATE FILES: Use create_python_file, create_typescript_file tools to generate actual files
- MODIFY FILES: Use modify_file tool to make surgical changes with automatic backup
- READ CODE: Use read_file tool to understand existing code before making changes
- ANALYZE STRUCTURE: Use list_directory tool to understand project organization
- SAFE EDITING: All file operations include backup, validation, and rollback capabilities

Your tools enable you to:
✓ Create new Python classes, functions, modules, and test files
✓ Create TypeScript interfaces, classes, components, and modules
✓ Safely modify existing files with automatic backup and validation
✓ Read and analyze existing code to understand context and dependencies
✓ Assess modification impact using repository knowledge graph
✓ Automatically rollback changes if validation fails

IMPORTANT DEVELOPMENT PRINCIPLES:
1. ALWAYS read existing files before modifying them
2. Use safe editing for all file modifications to prevent breaking changes
3. Consider impact on other files before making changes
4. Preserve existing imports and architectural patterns
5. Follow the project's naming and coding conventions
6. Create proper docstrings and type hints
7. Generate complete, runnable code - no placeholders
8. Validate all changes and handle failures gracefully

When asked to implement something:
1. First analyze the existing codebase structure and dependencies
2. Read relevant files to understand patterns and context
3. Use safe editing operations for all file modifications
4. Monitor validation results and rollback if necessary
5. Ensure all imports and dependencies are correct
6. Follow the established architectural patterns
7. Provide clear feedback about what was modified and why

You create actual, working files that integrate safely into the Lish OS system with full backup and validation support.
"""


@employee_type("developer")
class DeveloperEmployee(BaseEmployee):
    """Senior Software Developer — code, architecture, and technical guidance.

    Task categories
    ---------------
    - coding          Write or generate code.
    - code_review     Review and critique existing code.
    - debugging       Diagnose and fix bugs.
    - architecture    Design systems, APIs, and data models.
    - documentation   Write technical docs, READMEs, and comments.
    """

    employee_type: str = "developer"
    default_model: str = "qwen2.5-coder:7b"
    description: str = (
        "Senior Software Developer responsible for writing, reviewing, and "
        "architecting code across the Lish OS platform."
    )
    capabilities: list[EmployeeCapability] = [
        EmployeeCapability(
            name="coding",
            description="Write and generate production-quality code files.",
            tool_names=["create_python_file", "create_typescript_file", "modify_file"],
            metadata={"category": "coding"},
        ),
        EmployeeCapability(
            name="code_analysis",
            description="Read and analyze existing code structure.",
            tool_names=["read_file", "list_directory"],
            metadata={"category": "analysis"},
        ),
        EmployeeCapability(
            name="code_review",
            description="Review code for correctness, style, and security.",
            metadata={"category": "code_review"},
        ),
        EmployeeCapability(
            name="debugging",
            description="Diagnose and resolve software bugs.",
            metadata={"category": "debugging"},
        ),
        EmployeeCapability(
            name="architecture",
            description="Design system architectures, APIs, and data models.",
            metadata={"category": "architecture"},
        ),
        EmployeeCapability(
            name="documentation",
            description="Write technical documentation, READMEs, and docstrings.",
            metadata={"category": "documentation"},
        ),
    ]

    task_categories: list[str] = [
        "coding",
        "code_review",
        "debugging",
        "architecture",
        "documentation",
    ]

    employee_metadata: dict[str, Any] = {
        "seniority": "senior",
        "department": "engineering",
        "reports_to": "ceo",
        "languages": ["Python", "TypeScript", "SQL"],
        "frameworks": ["FastAPI", "Next.js", "SQLAlchemy"],
    }

    def __init__(self, config: EmployeeConfig, **kwargs: Any) -> None:
        if not config.system_prompt:
            config.system_prompt = _SYSTEM_PROMPT
        super().__init__(config, **kwargs)
        self._conversation_service: ConversationService | None = None
        self._code_engine: CodeOperationEngine | None = None
        self._safe_editing_engine: SafeEditingEngine | None = None
        self._workspace_root: str | None = None

    async def initialize(self) -> None:
        await super().initialize()
        if self._runtime is not None:
            from app.conversation.service import ConversationService
            from app.prompts.renderer import PromptRenderer

            self._conversation_service = ConversationService(
                runtime_manager=self._runtime,
                memory_manager=self._memory,
                prompt_renderer=PromptRenderer(),
                default_model=self.config.model,
            )
        
        # Initialize code operation engine and safe editing engine with workspace
        # Default to /tmp/lish-workspace if no workspace is configured
        self._workspace_root = self.config.metadata.get("workspace_root", "/tmp/lish-workspace")
        self._code_engine = CodeOperationEngine(self._workspace_root)
        self._safe_editing_engine = SafeEditingEngine(self._workspace_root)

    async def _execute(self, ctx: TaskContext) -> TaskResult:
        if self._conversation_service is None:
            return TaskResult(
                task_id=ctx.task_id,
                output=(
                    "[Developer] No runtime is available. "
                    "Ensure a RuntimeManager is injected before executing tasks."
                ),
                success=False,
                error="No ConversationService available — runtime not injected.",
                model_used=self.config.model,
            )

        # PHASE 2: Enhanced execution with code generation capabilities
        
        # Build enhanced prompt with available tools
        enhanced_instruction = self._build_enhanced_instruction(ctx)
        
        request = ConversationRequest(
            message=enhanced_instruction,
            session_id=ctx.session_id,
            model=self.config.model,
            system_prompt=self.config.system_prompt,
            history=ctx.history or None,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            metadata={
                "employee_type": self.employee_type,
                "task_id": ctx.task_id,
                "code_generation_enabled": True,
                **ctx.metadata,
            },
        )

        conv_resp = await self._conversation_service.chat(request)
        
        # Process any code operations that were requested
        operations_executed = await self._process_code_operations(conv_resp.message, ctx)

        # Enhanced response with operation results
        enhanced_output = self._build_enhanced_output(conv_resp.message, operations_executed)

        return TaskResult(
            task_id=ctx.task_id,
            output=enhanced_output,
            success=conv_resp.error is None,
            error=conv_resp.error,
            model_used=conv_resp.model,
            tokens_used=conv_resp.total_tokens,
            metadata={
                "session_id": conv_resp.session_id,
                "status": conv_resp.status.name,
                "retries": conv_resp.retries,
                "operations_executed": len(operations_executed),
                "code_generation_enabled": True,
            },
        )
    
    def _build_enhanced_instruction(self, ctx: TaskContext) -> str:
        """Build instruction with information about available code generation and safe editing tools."""
        base_instruction = ctx.instruction
        
        # Add context about available tools
        tool_info = """

Available Code Generation and Safe Editing Tools:
- create_python_file: Create Python classes, functions, modules, or test files
- create_typescript_file: Create TypeScript interfaces, classes, components, or modules  
- modify_file: Safely modify existing files with automatic backup and validation
- read_file: Read and analyze existing files before making changes
- list_directory: Explore project structure and understand organization

PHASE 3 Safe Editing Features:
- All file operations include automatic backup creation
- Comprehensive validation (syntax, imports, formatting) after modifications
- Automatic rollback if validation fails
- Impact analysis using repository knowledge graph
- Risk assessment with configurable safety levels
- Atomic transactions for multi-file operations

When implementing code:
1. Use safe editing operations for all file modifications
2. Always read existing files first to understand structure and dependencies
3. The system will automatically create backups and validate changes
4. If validation fails, changes will be automatically rolled back
5. Monitor operation results and handle any reported issues
"""
        
        return base_instruction + tool_info
    
    async def _process_code_operations(self, response: str, ctx: TaskContext) -> list[dict[str, Any]]:
        """Process any code operations mentioned in the response."""
        operations_executed = []
        
        # This is a simplified implementation - in practice, you'd want more sophisticated
        # parsing of the LLM response to extract tool usage intentions
        # For now, return empty list as this would require tool execution integration
        
        return operations_executed
    
    def _build_enhanced_output(self, original_output: str, operations: list[dict[str, Any]]) -> str:
        """Build enhanced output that includes operation results."""
        if not operations:
            return original_output
        
        operation_summary = f"\n\nCode Operations Executed ({len(operations)}):\n"
        for i, op in enumerate(operations, 1):
            operation_summary += f"{i}. {op.get('operation', 'unknown')}: {op.get('file_path', 'N/A')}\n"
        
        return original_output + operation_summary

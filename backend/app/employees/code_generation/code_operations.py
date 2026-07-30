"""Code Operations — structured operations for file creation and modification.

Provides atomic operations that employees can use to:
- Create new files with proper structure
- Modify existing files while preserving formatting
- Refactor code while maintaining imports and architecture
- Generate boilerplate and scaffolding

All operations are traceable and reversible.
"""

from __future__ import annotations

import os
import re
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum, auto
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


class OperationType(Enum):
    """Types of code operations."""
    CREATE_FILE = auto()
    MODIFY_FILE = auto()
    DELETE_FILE = auto()
    MOVE_FILE = auto()
    CREATE_DIRECTORY = auto()
    REFACTOR_CODE = auto()


@dataclass
class FileContent:
    """Represents file content with metadata."""
    content: str
    encoding: str = "utf-8"
    line_ending: str = "\n"
    
    @property
    def lines(self) -> list[str]:
        """Get content as lines."""
        return self.content.split(self.line_ending)
    
    @classmethod
    def from_lines(cls, lines: list[str], encoding: str = "utf-8", line_ending: str = "\n") -> FileContent:
        """Create from lines."""
        return cls(
            content=line_ending.join(lines),
            encoding=encoding,
            line_ending=line_ending
        )


@dataclass 
class CodeOperation:
    """Base class for all code operations."""
    operation_type: OperationType
    target_path: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> dict[str, Any]:
        """Serialize operation to dict."""
        return {
            "operation_type": self.operation_type.name,
            "target_path": self.target_path,
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata,
        }


@dataclass
class CreateFileOperation(CodeOperation):
    """Operation to create a new file."""
    content: FileContent = None  # Will be required but with default for dataclass compatibility
    overwrite: bool = False
    
    def __post_init__(self):
        if self.content is None:
            raise ValueError("content is required for CreateFileOperation")
        self.operation_type = OperationType.CREATE_FILE
    
    def to_dict(self) -> dict[str, Any]:
        result = super().to_dict()
        result.update({
            "content_preview": self.content.content[:200] + ("..." if len(self.content.content) > 200 else ""),
            "content_lines": len(self.content.lines),
            "overwrite": self.overwrite,
        })
        return result


@dataclass
class ModifyFileOperation(CodeOperation):
    """Operation to modify an existing file."""
    modifications: list[dict[str, Any]] = field(default_factory=list)  # List of modification specs
    preserve_formatting: bool = True
    backup_original: bool = True
    
    def __post_init__(self):
        self.operation_type = OperationType.MODIFY_FILE
    
    def to_dict(self) -> dict[str, Any]:
        result = super().to_dict()
        result.update({
            "modification_count": len(self.modifications),
            "preserve_formatting": self.preserve_formatting,
            "backup_original": self.backup_original,
        })
        return result


@dataclass
class RefactorOperation(CodeOperation):
    """Operation to refactor code structure."""
    refactor_type: str = ""  # "rename_function", "extract_method", "move_class", etc.
    source_element: str = ""  # What to refactor
    target_element: str = ""  # What to refactor to
    scope: str = "file"  # "file", "module", "project"
    
    def __post_init__(self):
        self.operation_type = OperationType.REFACTOR_CODE
    
    def to_dict(self) -> dict[str, Any]:
        result = super().to_dict()
        result.update({
            "refactor_type": self.refactor_type,
            "source_element": self.source_element,
            "target_element": self.target_element,
            "scope": self.scope,
        })
        return result


class CodeGenerator:
    """Base class for language-specific code generators."""
    
    def __init__(self, language: str):
        self.language = language
        self.logger = logger.bind(language=language)
    
    def detect_imports(self, content: str) -> list[str]:
        """Extract import statements from code."""
        if self.language.lower() == "python":
            return self._detect_python_imports(content)
        elif self.language.lower() in ["typescript", "javascript"]:
            return self._detect_ts_imports(content)
        return []
    
    def _detect_python_imports(self, content: str) -> list[str]:
        """Extract Python import statements."""
        import_pattern = r'^(?:from\s+[\w\.]+\s+import\s+.+|import\s+[\w\.,\s]+)$'
        imports = []
        for line in content.split('\n'):
            if re.match(import_pattern, line.strip()):
                imports.append(line.strip())
        return imports
    
    def _detect_ts_imports(self, content: str) -> list[str]:
        """Extract TypeScript/JavaScript import statements."""
        import_pattern = r'^import\s+.*?from\s+[\'"][^\'"]+[\'"];?$'
        imports = []
        for line in content.split('\n'):
            if re.match(import_pattern, line.strip()):
                imports.append(line.strip())
        return imports
    
    def preserve_code_structure(self, original: str, modified: str) -> str:
        """Preserve important structural elements when modifying code."""
        # Preserve imports from original if not in modified
        original_imports = self.detect_imports(original)
        modified_imports = self.detect_imports(modified)
        
        # Add missing imports to the top of modified code
        missing_imports = [imp for imp in original_imports if imp not in modified_imports]
        if missing_imports:
            import_section = '\n'.join(missing_imports) + '\n\n'
            # Insert after any docstring or shebang
            modified_lines = modified.split('\n')
            insert_idx = 0
            
            # Skip shebang
            if modified_lines and modified_lines[0].startswith('#!'):
                insert_idx = 1
            
            # Skip module docstring
            if (insert_idx < len(modified_lines) and 
                modified_lines[insert_idx].strip().startswith('"""')):
                # Find end of docstring
                for i in range(insert_idx + 1, len(modified_lines)):
                    if modified_lines[i].strip().endswith('"""'):
                        insert_idx = i + 1
                        break
            
            # Insert imports
            modified_lines.insert(insert_idx, import_section.strip())
            modified = '\n'.join(modified_lines)
        
        return modified


class PythonCodeGenerator(CodeGenerator):
    """Python-specific code generator."""
    
    def __init__(self):
        super().__init__("Python")
    
    def create_class_file(self, class_name: str, base_classes: list[str] = None, 
                         docstring: str = "", methods: list[dict] = None) -> FileContent:
        """Generate a Python class file."""
        lines = []
        
        # Add docstring if provided
        if docstring:
            lines.extend(['"""' + docstring + '"""', ''])
        
        # Add imports based on base classes
        if base_classes:
            # Add common imports
            lines.extend([
                'from __future__ import annotations',
                'from abc import ABC, abstractmethod',
                'from typing import Any',
                ''
            ])
        
        # Class definition
        if base_classes:
            class_def = f"class {class_name}({', '.join(base_classes)}):"
        else:
            class_def = f"class {class_name}:"
        
        lines.append(class_def)
        
        # Class docstring
        lines.extend([
            '    """' + (docstring or f"{class_name} class.") + '"""',
            ''
        ])
        
        # Add methods
        if methods:
            for method in methods:
                lines.extend(self._generate_method(method))
        else:
            lines.extend(['    pass', ''])
        
        return FileContent('\n'.join(lines))
    
    def create_function_file(self, functions: list[dict], docstring: str = "") -> FileContent:
        """Generate a Python file with functions."""
        lines = []
        
        if docstring:
            lines.extend(['"""' + docstring + '"""', ''])
        
        # Add common imports
        lines.extend([
            'from __future__ import annotations',
            'from typing import Any',
            ''
        ])
        
        for func in functions:
            lines.extend(self._generate_function(func))
        
        return FileContent('\n'.join(lines))
    
    def _generate_method(self, method_spec: dict) -> list[str]:
        """Generate method code from specification."""
        name = method_spec.get('name', 'new_method')
        args = method_spec.get('args', ['self'])
        return_type = method_spec.get('return_type', 'None')
        docstring = method_spec.get('docstring', f'{name} method.')
        body = method_spec.get('body', ['pass'])
        
        lines = []
        args_str = ', '.join(args)
        lines.append(f'    def {name}({args_str}) -> {return_type}:')
        lines.append(f'        """{docstring}"""')
        
        for line in body:
            lines.append(f'        {line}')
        
        lines.append('')
        return lines
    
    def _generate_function(self, func_spec: dict) -> list[str]:
        """Generate function code from specification."""
        name = func_spec.get('name', 'new_function')
        args = func_spec.get('args', [])
        return_type = func_spec.get('return_type', 'None')
        docstring = func_spec.get('docstring', f'{name} function.')
        body = func_spec.get('body', ['pass'])
        
        lines = []
        args_str = ', '.join(args)
        lines.append(f'def {name}({args_str}) -> {return_type}:')
        lines.append(f'    """{docstring}"""')
        
        for line in body:
            lines.append(f'    {line}')
        
        lines.extend(['', ''])
        return lines


class TypeScriptCodeGenerator(CodeGenerator):
    """TypeScript/JavaScript-specific code generator."""
    
    def __init__(self):
        super().__init__("TypeScript")
    
    def create_interface_file(self, interface_name: str, properties: list[dict], 
                            extends: list[str] = None) -> FileContent:
        """Generate a TypeScript interface file."""
        lines = []
        
        # Add extends clause if provided
        extends_clause = f" extends {', '.join(extends)}" if extends else ""
        
        lines.append(f"export interface {interface_name}{extends_clause} {{")
        
        for prop in properties:
            name = prop.get('name', 'property')
            type_def = prop.get('type', 'any')
            optional = prop.get('optional', False)
            description = prop.get('description', '')
            
            if description:
                lines.append(f"  /** {description} */")
            
            optional_marker = '?' if optional else ''
            lines.append(f"  {name}{optional_marker}: {type_def};")
        
        lines.append("}")
        
        return FileContent('\n'.join(lines))
    
    def create_class_file(self, class_name: str, implements: list[str] = None,
                         properties: list[dict] = None, methods: list[dict] = None) -> FileContent:
        """Generate a TypeScript class file."""
        lines = []
        
        # Class definition
        implements_clause = f" implements {', '.join(implements)}" if implements else ""
        lines.append(f"export class {class_name}{implements_clause} {{")
        
        # Properties
        if properties:
            for prop in properties:
                name = prop.get('name', 'property')
                type_def = prop.get('type', 'any')
                access = prop.get('access', 'public')
                default_value = prop.get('default', '')
                
                default_clause = f" = {default_value}" if default_value else ""
                lines.append(f"  {access} {name}: {type_def}{default_clause};")
        
        if properties:
            lines.append("")
        
        # Methods
        if methods:
            for method in methods:
                lines.extend(self._generate_ts_method(method))
        
        lines.append("}")
        
        return FileContent('\n'.join(lines))
    
    def _generate_ts_method(self, method_spec: dict) -> list[str]:
        """Generate TypeScript method code."""
        name = method_spec.get('name', 'newMethod')
        args = method_spec.get('args', [])
        return_type = method_spec.get('return_type', 'void')
        access = method_spec.get('access', 'public')
        body = method_spec.get('body', ['// TODO: Implement'])
        
        lines = []
        args_str = ', '.join(args)
        lines.append(f"  {access} {name}({args_str}): {return_type} {{")
        
        for line in body:
            lines.append(f"    {line}")
        
        lines.append("  }")
        lines.append("")
        
        return lines


class CodeOperationEngine:
    """Executes code operations with proper validation and error handling."""
    
    def __init__(self, workspace_root: str):
        self.workspace_root = Path(workspace_root)
        self.generators = {
            "python": PythonCodeGenerator(),
            "typescript": TypeScriptCodeGenerator(),
            "javascript": TypeScriptCodeGenerator(),  # Reuse TS generator
        }
        self.operation_log: list[CodeOperation] = []
        self.logger = logger.bind(workspace=str(workspace_root))
    
    def detect_language(self, file_path: str) -> str:
        """Detect programming language from file extension."""
        ext = Path(file_path).suffix.lower()
        lang_map = {
            '.py': 'python',
            '.ts': 'typescript',
            '.tsx': 'typescript',
            '.js': 'javascript',
            '.jsx': 'javascript',
            '.java': 'java',
            '.go': 'go',
            '.rs': 'rust',
            '.rb': 'ruby',
            '.php': 'php',
        }
        return lang_map.get(ext, 'unknown')
    
    def validate_path(self, target_path: str) -> bool:
        """Validate that the target path is within the workspace."""
        try:
            full_path = (self.workspace_root / target_path).resolve()
            return str(full_path).startswith(str(self.workspace_root.resolve()))
        except Exception:
            return False
    
    async def execute_create_file(self, operation: CreateFileOperation) -> dict[str, Any]:
        """Execute a file creation operation."""
        if not self.validate_path(operation.target_path):
            raise ValueError(f"Invalid path: {operation.target_path}")
        
        full_path = self.workspace_root / operation.target_path
        
        # Check if file exists
        if full_path.exists() and not operation.overwrite:
            raise FileExistsError(f"File already exists: {operation.target_path}")
        
        # Create directory if needed
        full_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Backup existing file if overwriting
        backup_path = None
        if full_path.exists() and operation.overwrite:
            backup_path = f"{full_path}.backup.{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}"
            shutil.copy2(full_path, backup_path)
        
        # Write content
        with open(full_path, 'w', encoding=operation.content.encoding) as f:
            f.write(operation.content.content)
        
        # Log operation
        self.operation_log.append(operation)
        
        result = {
            "success": True,
            "file_path": operation.target_path,
            "lines_written": len(operation.content.lines),
            "backup_path": backup_path,
            "language": self.detect_language(operation.target_path),
        }
        
        self.logger.info(
            "file created", 
            path=operation.target_path,
            lines=len(operation.content.lines),
            overwrite=operation.overwrite
        )
        
        return result
    
    async def execute_modify_file(self, operation: ModifyFileOperation) -> dict[str, Any]:
        """Execute a file modification operation."""
        if not self.validate_path(operation.target_path):
            raise ValueError(f"Invalid path: {operation.target_path}")
        
        full_path = self.workspace_root / operation.target_path
        
        if not full_path.exists():
            raise FileNotFoundError(f"File not found: {operation.target_path}")
        
        # Read original content
        with open(full_path, 'r', encoding='utf-8') as f:
            original_content = f.read()
        
        # Backup original if requested
        backup_path = None
        if operation.backup_original:
            backup_path = f"{full_path}.backup.{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}"
            shutil.copy2(full_path, backup_path)
        
        # Apply modifications
        modified_content = original_content
        modifications_applied = []
        
        for mod in operation.modifications:
            try:
                if mod.get("type") == "replace":
                    modified_content = modified_content.replace(
                        mod["old_text"], 
                        mod["new_text"]
                    )
                    modifications_applied.append(mod)
                elif mod.get("type") == "regex_replace":
                    modified_content = re.sub(
                        mod["pattern"],
                        mod["replacement"],
                        modified_content,
                        flags=mod.get("flags", 0)
                    )
                    modifications_applied.append(mod)
                elif mod.get("type") == "insert_at_line":
                    lines = modified_content.split('\n')
                    line_num = mod["line_number"]
                    if 0 <= line_num <= len(lines):
                        lines.insert(line_num, mod["content"])
                        modified_content = '\n'.join(lines)
                        modifications_applied.append(mod)
            except Exception as e:
                self.logger.warning("modification failed", mod=mod, error=str(e))
        
        # Preserve formatting if requested
        if operation.preserve_formatting:
            language = self.detect_language(operation.target_path)
            if language in self.generators:
                modified_content = self.generators[language].preserve_code_structure(
                    original_content, modified_content
                )
        
        # Write modified content
        with open(full_path, 'w', encoding='utf-8') as f:
            f.write(modified_content)
        
        # Log operation
        self.operation_log.append(operation)
        
        result = {
            "success": True,
            "file_path": operation.target_path,
            "modifications_applied": len(modifications_applied),
            "modifications_failed": len(operation.modifications) - len(modifications_applied),
            "backup_path": backup_path,
            "original_lines": len(original_content.split('\n')),
            "modified_lines": len(modified_content.split('\n')),
        }
        
        self.logger.info(
            "file modified",
            path=operation.target_path,
            modifications=len(modifications_applied)
        )
        
        return result
    
    def get_operation_log(self) -> list[dict[str, Any]]:
        """Get the log of all operations performed."""
        return [op.to_dict() for op in self.operation_log]
    
    def clear_operation_log(self) -> None:
        """Clear the operation log."""
        self.operation_log.clear()
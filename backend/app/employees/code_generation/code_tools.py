"""Code Generation Tools — tools that employees can use for actual code generation.

These tools enable AI employees to:
- Create files with proper structure
- Modify existing files safely
- Refactor code while preserving architecture
- Generate boilerplate and migrations
"""

from __future__ import annotations

import json
from typing import Any

from app.core.logging import get_logger
from app.employees.code_generation.code_operations import (
    CodeOperationEngine,
    CreateFileOperation,
    FileContent,
    ModifyFileOperation,
    PythonCodeGenerator,
    TypeScriptCodeGenerator,
)
from app.tools.base_tool import BaseTool, ToolParameter, ToolResult

logger = get_logger(__name__)


class CreatePythonFileTool(BaseTool):
    """Tool for creating Python files with proper structure."""
    
    name = "create_python_file"
    description = "Create a new Python file with classes, functions, or modules."
    category = "code_generation"
    tags = ["python", "file_creation", "coding"]
    
    parameters = [
        ToolParameter("file_path", type="string", required=True, 
                     description="Relative path where to create the file (e.g., 'app/models/user.py')"),
        ToolParameter("file_type", type="string", required=True,
                     description="Type of file to create: 'class', 'function', 'module', 'test'"),
        ToolParameter("name", type="string", required=True,
                     description="Primary name (class name, main function name, or module name)"),
        ToolParameter("docstring", type="string", required=False,
                     description="Module or class-level docstring"),
        ToolParameter("base_classes", type="array", required=False,
                     description="List of base classes (for class files)"),
        ToolParameter("methods", type="array", required=False,
                     description="List of method specifications (for class files)"),
        ToolParameter("functions", type="array", required=False,
                     description="List of function specifications (for function files)"),
        ToolParameter("imports", type="array", required=False,
                     description="List of import statements to include"),
        ToolParameter("overwrite", type="boolean", required=False,
                     description="Whether to overwrite existing file (default: false)"),
    ]
    
    async def run(self, input_data: dict[str, Any]) -> ToolResult:
        try:
            file_path = input_data["file_path"]
            file_type = input_data["file_type"]
            name = input_data["name"]
            docstring = input_data.get("docstring", "")
            base_classes = input_data.get("base_classes", [])
            methods = input_data.get("methods", [])
            functions = input_data.get("functions", [])
            imports = input_data.get("imports", [])
            overwrite = input_data.get("overwrite", False)
            
            # Create code generator
            generator = PythonCodeGenerator()
            
            # Generate content based on file type
            if file_type == "class":
                content = generator.create_class_file(
                    class_name=name,
                    base_classes=base_classes,
                    docstring=docstring,
                    methods=methods
                )
            elif file_type == "function":
                content = generator.create_function_file(
                    functions=functions or [{"name": name, "docstring": docstring}],
                    docstring=docstring
                )
            elif file_type == "module":
                # Create a basic module with docstring and imports
                lines = []
                if docstring:
                    lines.extend(['"""' + docstring + '"""', ''])
                
                # Add imports
                if imports:
                    lines.extend(imports)
                    lines.append('')
                
                # Add placeholder content for modules
                lines.extend([
                    f'# {name} module implementation',
                    '',
                    '# TODO: Add module implementation',
                ])
                
                content = FileContent('\n'.join(lines))
            elif file_type == "test":
                # Create a test file
                lines = []
                if docstring:
                    lines.extend(['"""' + docstring + '"""', ''])
                
                lines.extend([
                    'import pytest',
                    'from unittest.mock import Mock, patch',
                    '',
                ])
                
                if imports:
                    lines.extend(imports)
                    lines.append('')
                
                # Add test class
                lines.extend([
                    f'class Test{name.replace("_", "").title()}:',
                    f'    """Test cases for {name}."""',
                    '',
                    '    def test_placeholder(self):',
                    '        """Placeholder test case."""',
                    '        assert True  # TODO: Implement actual tests',
                ])
                
                content = FileContent('\n'.join(lines))
            else:
                return ToolResult.error_result(
                    f"Unknown file_type: {file_type}. Must be 'class', 'function', 'module', or 'test'."
                )
            
            # Add custom imports if provided
            if imports and file_type not in ["module"]:  # Module handles imports separately
                import_section = '\n'.join(imports) + '\n\n'
                content.content = import_section + content.content
            
            # Create operation
            operation = CreateFileOperation(
                target_path=file_path,
                content=content,
                overwrite=overwrite,
                metadata={
                    "file_type": file_type,
                    "name": name,
                    "generated_by": "create_python_file_tool"
                }
            )
            
            # Execute operation (workspace root will be injected by the employee)
            # For now, return the operation details
            return ToolResult.success_result({
                "operation": "create_file",
                "file_path": file_path,
                "file_type": file_type,
                "name": name,
                "content_preview": content.content[:300] + ("..." if len(content.content) > 300 else ""),
                "content_lines": len(content.lines),
                "operation_data": operation.to_dict(),
            })
            
        except Exception as e:
            logger.error("create_python_file_tool failed", error=str(e), exc_info=True)
            return ToolResult.error_result(f"Failed to create Python file: {str(e)}")


class ModifyFileTool(BaseTool):
    """Tool for modifying existing files with structured changes."""
    
    name = "modify_file"
    description = "Modify an existing file with structured changes (replace, insert, regex)."
    category = "code_generation"
    tags = ["file_modification", "coding", "refactoring"]
    
    parameters = [
        ToolParameter("file_path", type="string", required=True,
                     description="Relative path to the file to modify"),
        ToolParameter("modifications", type="array", required=True,
                     description="List of modifications to apply"),
        ToolParameter("preserve_formatting", type="boolean", required=False,
                     description="Whether to preserve code formatting (default: true)"),
        ToolParameter("backup_original", type="boolean", required=False,
                     description="Whether to create backup of original (default: true)"),
    ]
    
    async def run(self, input_data: dict[str, Any]) -> ToolResult:
        try:
            file_path = input_data["file_path"]
            modifications = input_data["modifications"]
            preserve_formatting = input_data.get("preserve_formatting", True)
            backup_original = input_data.get("backup_original", True)
            
            # Validate modifications
            valid_mod_types = ["replace", "regex_replace", "insert_at_line"]
            for i, mod in enumerate(modifications):
                if not isinstance(mod, dict) or "type" not in mod:
                    return ToolResult.error_result(
                        f"Modification {i} is missing 'type' field"
                    )
                
                if mod["type"] not in valid_mod_types:
                    return ToolResult.error_result(
                        f"Modification {i} has invalid type '{mod['type']}'. "
                        f"Valid types: {valid_mod_types}"
                    )
                
                # Validate required fields for each type
                if mod["type"] == "replace":
                    if "old_text" not in mod or "new_text" not in mod:
                        return ToolResult.error_result(
                            f"Replace modification {i} missing 'old_text' or 'new_text'"
                        )
                elif mod["type"] == "regex_replace":
                    if "pattern" not in mod or "replacement" not in mod:
                        return ToolResult.error_result(
                            f"Regex replace modification {i} missing 'pattern' or 'replacement'"
                        )
                elif mod["type"] == "insert_at_line":
                    if "line_number" not in mod or "content" not in mod:
                        return ToolResult.error_result(
                            f"Insert modification {i} missing 'line_number' or 'content'"
                        )
            
            # Create operation
            operation = ModifyFileOperation(
                target_path=file_path,
                modifications=modifications,
                preserve_formatting=preserve_formatting,
                backup_original=backup_original,
                metadata={
                    "generated_by": "modify_file_tool"
                }
            )
            
            return ToolResult.success_result({
                "operation": "modify_file",
                "file_path": file_path,
                "modification_count": len(modifications),
                "preserve_formatting": preserve_formatting,
                "backup_original": backup_original,
                "operation_data": operation.to_dict(),
            })
            
        except Exception as e:
            logger.error("modify_file_tool failed", error=str(e), exc_info=True)
            return ToolResult.error_result(f"Failed to modify file: {str(e)}")


class CreateTypeScriptFileTool(BaseTool):
    """Tool for creating TypeScript files with proper structure."""
    
    name = "create_typescript_file"
    description = "Create a new TypeScript file with interfaces, classes, or components."
    category = "code_generation"
    tags = ["typescript", "file_creation", "coding"]
    
    parameters = [
        ToolParameter("file_path", type="string", required=True,
                     description="Relative path where to create the file"),
        ToolParameter("file_type", type="string", required=True,
                     description="Type of file: 'interface', 'class', 'component', 'module'"),
        ToolParameter("name", type="string", required=True,
                     description="Primary name (interface, class, or component name)"),
        ToolParameter("properties", type="array", required=False,
                     description="List of properties (for interfaces/classes)"),
        ToolParameter("methods", type="array", required=False,
                     description="List of method specifications (for classes)"),
        ToolParameter("extends", type="array", required=False,
                     description="List of interfaces/classes to extend"),
        ToolParameter("implements", type="array", required=False,
                     description="List of interfaces to implement"),
        ToolParameter("imports", type="array", required=False,
                     description="List of import statements"),
        ToolParameter("overwrite", type="boolean", required=False,
                     description="Whether to overwrite existing file"),
    ]
    
    async def run(self, input_data: dict[str, Any]) -> ToolResult:
        try:
            file_path = input_data["file_path"]
            file_type = input_data["file_type"]
            name = input_data["name"]
            properties = input_data.get("properties", [])
            methods = input_data.get("methods", [])
            extends = input_data.get("extends", [])
            implements = input_data.get("implements", [])
            imports = input_data.get("imports", [])
            overwrite = input_data.get("overwrite", False)
            
            generator = TypeScriptCodeGenerator()
            
            if file_type == "interface":
                content = generator.create_interface_file(
                    interface_name=name,
                    properties=properties,
                    extends=extends
                )
            elif file_type == "class":
                content = generator.create_class_file(
                    class_name=name,
                    implements=implements,
                    properties=properties,
                    methods=methods
                )
            elif file_type == "component":
                # Create React component
                lines = []
                
                # Add imports for React components
                lines.extend([
                    "import React from 'react';",
                    ""
                ])
                
                if imports:
                    lines.extend(imports)
                    lines.append("")
                
                # Component interface if properties provided
                if properties:
                    lines.append(f"interface {name}Props {{")
                    for prop in properties:
                        prop_name = prop.get('name', 'prop')
                        prop_type = prop.get('type', 'any')
                        optional = '?' if prop.get('optional', False) else ''
                        lines.append(f"  {prop_name}{optional}: {prop_type};")
                    lines.extend(["}", ""])
                
                # Component function
                props_param = f"props: {name}Props" if properties else ""
                lines.extend([
                    f"export const {name}: React.FC<{name}Props> = ({props_param}) => {{",
                    "  return (",
                    "    <div>",
                    f"      {{/* TODO: Implement {name} component */}}",
                    f"      <h1>{name} Component</h1>",
                    "    </div>",
                    "  );",
                    "};",
                    "",
                    f"export default {name};"
                ])
                
                content = FileContent('\n'.join(lines))
            elif file_type == "module":
                lines = []
                
                if imports:
                    lines.extend(imports)
                    lines.append("")
                
                lines.extend([
                    f"// {name} module",
                    "",
                    f"export const {name} = {{",
                    "  // TODO: Add module exports",
                    "};",
                    "",
                    f"export default {name};"
                ])
                
                content = FileContent('\n'.join(lines))
            else:
                return ToolResult.error_result(
                    f"Unknown file_type: {file_type}. Must be 'interface', 'class', 'component', or 'module'."
                )
            
            # Add imports to the beginning if not handled by generator
            if imports and file_type in ["interface", "class"]:
                import_section = '\n'.join(imports) + '\n\n'
                content.content = import_section + content.content
            
            operation = CreateFileOperation(
                target_path=file_path,
                content=content,
                overwrite=overwrite,
                metadata={
                    "file_type": file_type,
                    "name": name,
                    "generated_by": "create_typescript_file_tool"
                }
            )
            
            return ToolResult.success_result({
                "operation": "create_file",
                "file_path": file_path,
                "file_type": file_type,
                "name": name,
                "content_preview": content.content[:300] + ("..." if len(content.content) > 300 else ""),
                "content_lines": len(content.lines),
                "operation_data": operation.to_dict(),
            })
            
        except Exception as e:
            logger.error("create_typescript_file_tool failed", error=str(e), exc_info=True)
            return ToolResult.error_result(f"Failed to create TypeScript file: {str(e)}")


class ReadFileTool(BaseTool):
    """Tool for reading file contents to understand existing code before modifying."""
    
    name = "read_file"
    description = "Read the contents of a file to understand existing code structure."
    category = "code_analysis"
    tags = ["file_reading", "analysis", "coding"]
    
    parameters = [
        ToolParameter("file_path", type="string", required=True,
                     description="Relative path to the file to read"),
        ToolParameter("start_line", type="integer", required=False,
                     description="Starting line number (1-indexed)"),
        ToolParameter("end_line", type="integer", required=False,
                     description="Ending line number (1-indexed)"),
        ToolParameter("analyze", type="boolean", required=False,
                     description="Whether to include analysis of the file structure"),
    ]
    
    async def run(self, input_data: dict[str, Any]) -> ToolResult:
        try:
            file_path = input_data["file_path"]
            start_line = input_data.get("start_line")
            end_line = input_data.get("end_line")
            analyze = input_data.get("analyze", False)
            
            # Note: This tool would need access to the workspace through the employee
            # For now, return the intention to read the file
            
            result = {
                "operation": "read_file",
                "file_path": file_path,
                "start_line": start_line,
                "end_line": end_line,
                "analyze": analyze,
            }
            
            if analyze:
                result["analysis_requested"] = True
                result["analysis_note"] = "File analysis will include structure, imports, classes, functions"
            
            return ToolResult.success_result(result)
            
        except Exception as e:
            logger.error("read_file_tool failed", error=str(e), exc_info=True)
            return ToolResult.error_result(f"Failed to read file: {str(e)}")


class ListDirectoryTool(BaseTool):
    """Tool for listing directory contents to understand project structure."""
    
    name = "list_directory"
    description = "List the contents of a directory to understand project structure."
    category = "code_analysis"
    tags = ["directory_listing", "analysis", "structure"]
    
    parameters = [
        ToolParameter("directory_path", type="string", required=True,
                     description="Relative path to the directory to list"),
        ToolParameter("recursive", type="boolean", required=False,
                     description="Whether to list recursively (default: false)"),
        ToolParameter("file_types", type="array", required=False,
                     description="Filter by file extensions (e.g., ['.py', '.ts'])"),
    ]
    
    async def run(self, input_data: dict[str, Any]) -> ToolResult:
        try:
            directory_path = input_data["directory_path"]
            recursive = input_data.get("recursive", False)
            file_types = input_data.get("file_types", [])
            
            return ToolResult.success_result({
                "operation": "list_directory",
                "directory_path": directory_path,
                "recursive": recursive,
                "file_types": file_types,
            })
            
        except Exception as e:
            logger.error("list_directory_tool failed", error=str(e), exc_info=True)
            return ToolResult.error_result(f"Failed to list directory: {str(e)}")
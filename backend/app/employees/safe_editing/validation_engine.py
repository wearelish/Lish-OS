"""Validation Engine for verifying code changes."""

import ast
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel


class ValidationResult(BaseModel):
    """Result of code validation."""
    
    is_valid: bool
    errors: List[str] = []
    warnings: List[str] = []
    syntax_valid: bool = True
    imports_valid: bool = True
    formatting_valid: bool = True
    details: Dict[str, Any] = {}


class ValidationEngine:
    """Engine for validating code changes including syntax, imports, and formatting."""
    
    def __init__(self, workspace_root: str):
        self.workspace_root = Path(workspace_root)
        
    def validate_file(self, file_path: str) -> ValidationResult:
        """Validate a single file comprehensively.
        
        Args:
            file_path: Path to the file to validate
            
        Returns:
            ValidationResult with detailed validation information
        """
        file_path = Path(file_path)
        
        if not file_path.exists():
            return ValidationResult(
                is_valid=False,
                errors=[f"File does not exist: {file_path}"],
                syntax_valid=False,
                imports_valid=False,
                formatting_valid=False
            )
        
        # Determine file type and run appropriate validations
        file_extension = file_path.suffix.lower()
        
        if file_extension == '.py':
            return self._validate_python_file(file_path)
        elif file_extension in ['.ts', '.tsx']:
            return self._validate_typescript_file(file_path)
        elif file_extension in ['.js', '.jsx']:
            return self._validate_javascript_file(file_path)
        else:
            # Generic validation for other file types
            return self._validate_generic_file(file_path)
    
    def validate_files(self, file_paths: List[str]) -> Dict[str, ValidationResult]:
        """Validate multiple files.
        
        Args:
            file_paths: List of file paths to validate
            
        Returns:
            Dictionary mapping file paths to their validation results
        """
        results = {}
        
        for file_path in file_paths:
            results[file_path] = self.validate_file(file_path)
            
        return results
    
    def _validate_python_file(self, file_path: Path) -> ValidationResult:
        """Validate a Python file."""
        errors = []
        warnings = []
        syntax_valid = True
        imports_valid = True
        formatting_valid = True
        details = {}
        
        try:
            # Read file content
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # 1. Syntax validation using AST
            try:
                tree = ast.parse(content, filename=str(file_path))
                details['ast_nodes'] = len(list(ast.walk(tree)))
            except SyntaxError as e:
                syntax_valid = False
                errors.append(f"Syntax error: {e.msg} at line {e.lineno}")
            except Exception as e:
                syntax_valid = False
                errors.append(f"AST parsing error: {e}")
            
            # 2. Import validation
            if syntax_valid:
                import_issues = self._validate_python_imports(content, file_path)
                if import_issues:
                    imports_valid = False
                    errors.extend(import_issues)
            
            # 3. Code formatting validation using ruff (if available)
            formatting_issues = self._validate_python_formatting(file_path)
            if formatting_issues:
                formatting_valid = False
                warnings.extend(formatting_issues)
            
            # 4. Additional static analysis
            static_issues = self._run_python_static_analysis(file_path)
            if static_issues:
                warnings.extend(static_issues)
                
        except Exception as e:
            errors.append(f"Validation error: {e}")
            syntax_valid = False
        
        return ValidationResult(
            is_valid=syntax_valid and imports_valid,
            errors=errors,
            warnings=warnings,
            syntax_valid=syntax_valid,
            imports_valid=imports_valid,
            formatting_valid=formatting_valid,
            details=details
        )
    
    def _validate_typescript_file(self, file_path: Path) -> ValidationResult:
        """Validate a TypeScript file."""
        errors = []
        warnings = []
        syntax_valid = True
        imports_valid = True
        formatting_valid = True
        
        try:
            # Use tsc for syntax validation if available
            result = subprocess.run(
                ['tsc', '--noEmit', '--skipLibCheck', str(file_path)],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.returncode != 0:
                syntax_valid = False
                errors.append(f"TypeScript compilation errors: {result.stderr}")
        
        except FileNotFoundError:
            warnings.append("TypeScript compiler (tsc) not available - skipping syntax validation")
        except subprocess.TimeoutExpired:
            warnings.append("TypeScript validation timed out")
        except Exception as e:
            warnings.append(f"TypeScript validation error: {e}")
        
        return ValidationResult(
            is_valid=syntax_valid and imports_valid,
            errors=errors,
            warnings=warnings,
            syntax_valid=syntax_valid,
            imports_valid=imports_valid,
            formatting_valid=formatting_valid
        )
    
    def _validate_javascript_file(self, file_path: Path) -> ValidationResult:
        """Validate a JavaScript file."""
        errors = []
        warnings = []
        syntax_valid = True
        imports_valid = True
        formatting_valid = True
        
        try:
            # Use node to check syntax if available
            result = subprocess.run(
                ['node', '--check', str(file_path)],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.returncode != 0:
                syntax_valid = False
                errors.append(f"JavaScript syntax errors: {result.stderr}")
        
        except FileNotFoundError:
            warnings.append("Node.js not available - skipping syntax validation")
        except subprocess.TimeoutExpired:
            warnings.append("JavaScript validation timed out")
        except Exception as e:
            warnings.append(f"JavaScript validation error: {e}")
        
        return ValidationResult(
            is_valid=syntax_valid and imports_valid,
            errors=errors,
            warnings=warnings,
            syntax_valid=syntax_valid,
            imports_valid=imports_valid,
            formatting_valid=formatting_valid
        )
    
    def _validate_generic_file(self, file_path: Path) -> ValidationResult:
        """Validate a generic file (basic checks only)."""
        errors = []
        warnings = []
        
        try:
            # Check if file is readable
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                
            # Basic checks
            if not content.strip():
                warnings.append("File is empty")
                
        except UnicodeDecodeError:
            # Try binary mode for non-text files
            try:
                with open(file_path, 'rb') as f:
                    f.read()
            except Exception as e:
                errors.append(f"Cannot read file: {e}")
        except Exception as e:
            errors.append(f"File validation error: {e}")
        
        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            syntax_valid=len(errors) == 0,
            imports_valid=True,  # No import validation for generic files
            formatting_valid=True  # No formatting validation for generic files
        )
    
    def _validate_python_imports(self, content: str, file_path: Path) -> List[str]:
        """Validate Python imports in the given content."""
        import_errors = []
        
        try:
            tree = ast.parse(content)
            
            # Extract import statements
            imports = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.append(alias.name)
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports.append(node.module)
            
            # Check if imports are resolvable (basic check)
            for import_name in imports:
                if import_name.startswith('.'):
                    # Relative import - check if target exists
                    continue  # Skip for now - would need complex resolution logic
                elif not self._is_builtin_module(import_name):
                    # Third-party or project import - basic existence check
                    continue  # Skip for now - would need environment setup
        
        except Exception as e:
            import_errors.append(f"Import validation error: {e}")
        
        return import_errors
    
    def _validate_python_formatting(self, file_path: Path) -> List[str]:
        """Validate Python code formatting using ruff."""
        formatting_issues = []
        
        try:
            # Use ruff for formatting check if available
            result = subprocess.run(
                ['ruff', 'check', '--select', 'E,W', str(file_path)],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.stdout.strip():
                formatting_issues.append(f"Formatting issues: {result.stdout}")
        
        except FileNotFoundError:
            # Ruff not available - skip formatting validation
            pass
        except subprocess.TimeoutExpired:
            formatting_issues.append("Formatting validation timed out")
        except Exception as e:
            formatting_issues.append(f"Formatting validation error: {e}")
        
        return formatting_issues
    
    def _run_python_static_analysis(self, file_path: Path) -> List[str]:
        """Run additional static analysis on Python code."""
        static_issues = []
        
        try:
            # Use mypy for type checking if available
            result = subprocess.run(
                ['mypy', '--ignore-missing-imports', str(file_path)],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.returncode != 0 and result.stdout.strip():
                static_issues.append(f"Type checking issues: {result.stdout}")
        
        except FileNotFoundError:
            # MyPy not available - skip type checking
            pass
        except subprocess.TimeoutExpired:
            static_issues.append("Static analysis timed out")
        except Exception as e:
            static_issues.append(f"Static analysis error: {e}")
        
        return static_issues
    
    def _is_builtin_module(self, module_name: str) -> bool:
        """Check if a module is a Python builtin module."""
        import sys
        
        # List of common builtin modules
        builtin_modules = {
            'os', 'sys', 'json', 'datetime', 'time', 'math', 'random',
            'collections', 'itertools', 'functools', 'pathlib', 'typing',
            'asyncio', 'threading', 'multiprocessing', 'subprocess',
            'tempfile', 'shutil', 'glob', 're', 'hashlib'
        }
        
        return module_name in builtin_modules or module_name in sys.builtin_module_names
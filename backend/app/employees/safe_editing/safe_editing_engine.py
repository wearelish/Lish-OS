"""Safe Editing Engine - Main orchestrator for safe file operations."""

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel

from app.employees.safe_editing.backup_manager import BackupManager
from app.employees.safe_editing.edit_transaction import EditTransaction, TransactionState
from app.employees.safe_editing.impact_analyzer import ImpactAnalyzer
from app.employees.safe_editing.validation_engine import ValidationEngine


class SafeEditRequest(BaseModel):
    """Request for a safe file editing operation."""
    
    files: List[Dict[str, Any]]  # List of {file_path, operation_type, content}
    validate_before: bool = True
    validate_after: bool = True
    rollback_on_failure: bool = True
    max_risk_level: str = "medium"  # minimal, low, medium, high, critical
    description: Optional[str] = None


class SafeEditResult(BaseModel):
    """Result of a safe file editing operation."""
    
    transaction_id: str
    success: bool
    state: str
    files_modified: int
    files_validated: int
    error_message: Optional[str] = None
    warnings: List[str] = []
    execution_time_ms: int
    impact_summary: Dict[str, Any] = {}
    validation_summary: Dict[str, Any] = {}


class SafeEditingEngine:
    """Main orchestrator for safe file editing with comprehensive safety measures."""
    
    def __init__(self, workspace_root: str):
        self.workspace_root = Path(workspace_root)
        
        # Initialize components
        self.backup_manager = BackupManager(workspace_root)
        self.validation_engine = ValidationEngine(workspace_root)
        self.impact_analyzer = ImpactAnalyzer(workspace_root)
        
        # Active transactions
        self.active_transactions: Dict[str, EditTransaction] = {}
    
    async def execute_safe_edit(self, request: SafeEditRequest) -> SafeEditResult:
        """Execute a safe file editing operation.
        
        Args:
            request: SafeEditRequest containing file operations and safety preferences
            
        Returns:
            SafeEditResult with detailed operation results
        """
        start_time = datetime.now(timezone.utc)
        transaction_id = str(uuid.uuid4())
        
        try:
            # Create transaction
            transaction = EditTransaction(
                transaction_id=transaction_id,
                workspace_root=str(self.workspace_root),
                backup_manager=self.backup_manager,
                validation_engine=self.validation_engine,
                impact_analyzer=self.impact_analyzer
            )
            
            self.active_transactions[transaction_id] = transaction
            
            # Add operations to transaction
            for file_op in request.files:
                transaction.add_operation(
                    file_path=file_op["file_path"],
                    operation_type=file_op["operation_type"],
                    content=file_op.get("content")
                )
            
            # Pre-validation if requested
            if request.validate_before:
                pre_validation_success = await self._validate_before_edit(transaction, request)
                if not pre_validation_success:
                    return self._create_failed_result(transaction, start_time, "Pre-validation failed")
            
            # Risk assessment
            risk_assessment_success = await self._assess_risk_levels(transaction, request)
            if not risk_assessment_success:
                return self._create_failed_result(transaction, start_time, "Risk level too high")
            
            # Execute transaction
            success = await transaction.execute(
                validate_after_apply=request.validate_after,
                rollback_on_failure=request.rollback_on_failure
            )
            
            # Calculate execution time
            end_time = datetime.now(timezone.utc)
            execution_time_ms = int((end_time - start_time).total_seconds() * 1000)
            
            # Create result
            return SafeEditResult(
                transaction_id=transaction_id,
                success=success,
                state=transaction.state.value,
                files_modified=sum(1 for op in transaction.operations if op.applied),
                files_validated=sum(1 for op in transaction.operations if op.validated),
                error_message=transaction.error_message,
                warnings=self._extract_warnings(transaction),
                execution_time_ms=execution_time_ms,
                impact_summary=self._create_impact_summary(transaction),
                validation_summary=self._create_validation_summary(transaction)
            )
            
        except Exception as e:
            end_time = datetime.now(timezone.utc)
            execution_time_ms = int((end_time - start_time).total_seconds() * 1000)
            
            return SafeEditResult(
                transaction_id=transaction_id,
                success=False,
                state="failed",
                files_modified=0,
                files_validated=0,
                error_message=str(e),
                execution_time_ms=execution_time_ms
            )
        
        finally:
            # Clean up transaction from active list
            if transaction_id in self.active_transactions:
                del self.active_transactions[transaction_id]
    
    async def get_safe_modification_recommendations(self, file_paths: List[str]) -> Dict[str, Any]:
        """Get recommendations for safely modifying the specified files.
        
        Args:
            file_paths: List of file paths to analyze
            
        Returns:
            Dictionary with recommendations and safety information
        """
        # Analyze impact for all files
        impact_analyses = await self.impact_analyzer.analyze_batch_modification_impact(file_paths)
        
        # Get safe modification zones
        safe_zones = await self.impact_analyzer.get_safe_modification_zones()
        
        recommendations = {
            "safe_to_modify": [],
            "requires_caution": [],
            "high_risk": [],
            "recommended_order": [],
            "required_tests": [],
            "backup_required": True,
            "validation_required": True
        }
        
        all_test_files = set()
        
        for file_path in file_paths:
            analysis = impact_analyses.get(file_path)
            if not analysis:
                continue
            
            # Categorize by risk level
            if analysis.risk_level in ["minimal", "low"]:
                recommendations["safe_to_modify"].append(file_path)
            elif analysis.risk_level == "medium":
                recommendations["requires_caution"].append(file_path)
            else:
                recommendations["high_risk"].append(file_path)
            
            # Collect test files
            all_test_files.update(analysis.estimated_test_files)
            
            # Add to recommended order
            recommendations["recommended_order"].extend(analysis.suggested_modification_order)
        
        # Remove duplicates from recommended order while preserving sequence
        seen = set()
        unique_order = []
        for file_path in recommendations["recommended_order"]:
            if file_path not in seen:
                seen.add(file_path)
                unique_order.append(file_path)
        
        recommendations["recommended_order"] = unique_order
        recommendations["required_tests"] = list(all_test_files)
        
        return recommendations
    
    async def validate_workspace_integrity(self) -> Dict[str, Any]:
        """Validate the integrity of the entire workspace.
        
        Returns:
            Dictionary with workspace integrity information
        """
        # Find all code files in workspace
        code_files = []
        for pattern in ["**/*.py", "**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx"]:
            code_files.extend(self.workspace_root.glob(pattern))
        
        code_file_paths = [str(f) for f in code_files if f.is_file()]
        
        # Validate all files
        validation_results = self.validation_engine.validate_files(code_file_paths)
        
        # Summarize results
        total_files = len(validation_results)
        valid_files = sum(1 for result in validation_results.values() if result.is_valid)
        files_with_errors = sum(1 for result in validation_results.values() if result.errors)
        files_with_warnings = sum(1 for result in validation_results.values() if result.warnings)
        
        # Identify problematic files
        error_files = [
            file_path for file_path, result in validation_results.items()
            if result.errors
        ]
        
        warning_files = [
            file_path for file_path, result in validation_results.items()
            if result.warnings and result.is_valid
        ]
        
        return {
            "total_files": total_files,
            "valid_files": valid_files,
            "files_with_errors": files_with_errors,
            "files_with_warnings": files_with_warnings,
            "integrity_score": (valid_files / total_files * 100) if total_files > 0 else 100,
            "error_files": error_files[:10],  # Limit to first 10
            "warning_files": warning_files[:10],  # Limit to first 10
            "detailed_results": {
                file_path: {
                    "is_valid": result.is_valid,
                    "error_count": len(result.errors),
                    "warning_count": len(result.warnings),
                    "errors": result.errors[:3],  # First 3 errors
                    "warnings": result.warnings[:3]  # First 3 warnings
                }
                for file_path, result in list(validation_results.items())[:20]  # First 20 files
            }
        }
    
    def get_transaction_status(self, transaction_id: str) -> Optional[Dict[str, Any]]:
        """Get the status of a specific transaction.
        
        Args:
            transaction_id: ID of the transaction to check
            
        Returns:
            Transaction status information or None if not found
        """
        transaction = self.active_transactions.get(transaction_id)
        if not transaction:
            return None
        
        return transaction.get_summary()
    
    def list_active_transactions(self) -> List[Dict[str, Any]]:
        """List all active transactions.
        
        Returns:
            List of transaction summaries
        """
        return [
            transaction.get_summary()
            for transaction in self.active_transactions.values()
        ]
    
    async def _validate_before_edit(self, transaction: EditTransaction, request: SafeEditRequest) -> bool:
        """Validate files before editing."""
        files_to_validate = []
        
        for operation in transaction.operations:
            if operation.operation_type in ["modify"] and Path(operation.file_path).exists():
                files_to_validate.append(operation.file_path)
        
        if not files_to_validate:
            return True
        
        validation_results = self.validation_engine.validate_files(files_to_validate)
        
        # Check if any files have syntax errors that would prevent safe editing
        for file_path, result in validation_results.items():
            if not result.syntax_valid:
                transaction.error_message = f"Pre-validation failed: {file_path} has syntax errors"
                return False
        
        return True
    
    async def _assess_risk_levels(self, transaction: EditTransaction, request: SafeEditRequest) -> bool:
        """Assess risk levels and check against maximum allowed risk."""
        if not hasattr(transaction, 'impact_analyses') or not transaction.impact_analyses:
            # If impact analysis hasn't been done yet, do it now
            file_paths = [op.file_path for op in transaction.operations]
            transaction.impact_analyses = await self.impact_analyzer.analyze_batch_modification_impact(file_paths)
        
        # Define risk level hierarchy
        risk_levels = ["minimal", "low", "medium", "high", "critical"]
        max_risk_index = risk_levels.index(request.max_risk_level)
        
        # Check if any operations exceed the maximum risk level
        for file_path, analysis in transaction.impact_analyses.items():
            try:
                file_risk_index = risk_levels.index(analysis.risk_level)
                if file_risk_index > max_risk_index:
                    transaction.error_message = f"Risk level {analysis.risk_level} for {file_path} exceeds maximum allowed {request.max_risk_level}"
                    return False
            except ValueError:
                # Unknown risk level - treat as high risk
                if max_risk_index < 3:  # Less than "high"
                    transaction.error_message = f"Unknown risk level {analysis.risk_level} for {file_path}"
                    return False
        
        return True
    
    def _create_failed_result(self, transaction: EditTransaction, start_time: datetime, error_message: str) -> SafeEditResult:
        """Create a failed result for early failures."""
        end_time = datetime.now(timezone.utc)
        execution_time_ms = int((end_time - start_time).total_seconds() * 1000)
        
        return SafeEditResult(
            transaction_id=transaction.transaction_id,
            success=False,
            state="failed",
            files_modified=0,
            files_validated=0,
            error_message=error_message,
            execution_time_ms=execution_time_ms
        )
    
    def _extract_warnings(self, transaction: EditTransaction) -> List[str]:
        """Extract warnings from transaction validation results."""
        warnings = []
        
        for file_path, result in transaction.validation_results.items():
            if result.warnings:
                for warning in result.warnings:
                    warnings.append(f"{file_path}: {warning}")
        
        return warnings
    
    def _create_impact_summary(self, transaction: EditTransaction) -> Dict[str, Any]:
        """Create summary of impact analysis results."""
        if not transaction.impact_analyses:
            return {}
        
        total_affected = 0
        risk_distribution = {"minimal": 0, "low": 0, "medium": 0, "high": 0, "critical": 0}
        
        for analysis in transaction.impact_analyses.values():
            total_affected += len(analysis.directly_affected_files) + len(analysis.indirectly_affected_files)
            risk_distribution[analysis.risk_level] = risk_distribution.get(analysis.risk_level, 0) + 1
        
        return {
            "total_files_analyzed": len(transaction.impact_analyses),
            "total_affected_files": total_affected,
            "risk_distribution": risk_distribution,
            "files_by_risk": {
                risk_level: [
                    file_path for file_path, analysis in transaction.impact_analyses.items()
                    if analysis.risk_level == risk_level
                ]
                for risk_level in risk_distribution.keys()
            }
        }
    
    def _create_validation_summary(self, transaction: EditTransaction) -> Dict[str, Any]:
        """Create summary of validation results."""
        if not transaction.validation_results:
            return {}
        
        total_files = len(transaction.validation_results)
        valid_files = sum(1 for result in transaction.validation_results.values() if result.is_valid)
        syntax_errors = sum(1 for result in transaction.validation_results.values() if not result.syntax_valid)
        import_errors = sum(1 for result in transaction.validation_results.values() if not result.imports_valid)
        formatting_issues = sum(1 for result in transaction.validation_results.values() if not result.formatting_valid)
        
        return {
            "total_files_validated": total_files,
            "valid_files": valid_files,
            "validation_success_rate": (valid_files / total_files * 100) if total_files > 0 else 100,
            "syntax_errors": syntax_errors,
            "import_errors": import_errors,
            "formatting_issues": formatting_issues,
            "files_with_errors": [
                file_path for file_path, result in transaction.validation_results.items()
                if not result.is_valid
            ]
        }
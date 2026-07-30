"""Edit Transaction for atomic file operations with rollback capability."""

import asyncio
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from app.employees.safe_editing.backup_manager import BackupManager, BackupMetadata
from app.employees.safe_editing.validation_engine import ValidationEngine, ValidationResult
from app.employees.safe_editing.impact_analyzer import ImpactAnalyzer, ImpactAnalysis


class TransactionState(Enum):
    """States of an edit transaction."""
    PENDING = "pending"
    ANALYZING = "analyzing"
    BACKING_UP = "backing_up"
    APPLYING = "applying"
    VALIDATING = "validating"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class EditOperation(BaseModel):
    """A single file edit operation within a transaction."""
    
    file_path: str
    operation_type: str  # create, modify, delete
    content: Optional[str] = None
    backup_metadata: Optional[BackupMetadata] = None
    applied: bool = False
    validated: bool = False


class EditTransaction:
    """Manages atomic file editing operations with backup and rollback capability."""
    
    def __init__(
        self,
        transaction_id: str,
        workspace_root: str,
        backup_manager: Optional[BackupManager] = None,
        validation_engine: Optional[ValidationEngine] = None,
        impact_analyzer: Optional[ImpactAnalyzer] = None
    ):
        self.transaction_id = transaction_id
        self.workspace_root = Path(workspace_root)
        self.state = TransactionState.PENDING
        
        # Initialize managers
        self.backup_manager = backup_manager or BackupManager(workspace_root)
        self.validation_engine = validation_engine or ValidationEngine(workspace_root)
        self.impact_analyzer = impact_analyzer or ImpactAnalyzer(workspace_root)
        
        # Transaction data
        self.operations: List[EditOperation] = []
        self.impact_analyses: Dict[str, ImpactAnalysis] = {}
        self.validation_results: Dict[str, ValidationResult] = {}
        self.rollback_data: List[BackupMetadata] = []
        self.error_message: Optional[str] = None
        
    def add_operation(self, file_path: str, operation_type: str, content: Optional[str] = None) -> None:
        """Add a file operation to the transaction.
        
        Args:
            file_path: Path to the file to operate on
            operation_type: Type of operation (create, modify, delete)
            content: New content for create/modify operations
        """
        if self.state != TransactionState.PENDING:
            raise ValueError(f"Cannot add operations in state {self.state}")
        
        operation = EditOperation(
            file_path=file_path,
            operation_type=operation_type,
            content=content
        )
        
        self.operations.append(operation)
    
    async def execute(self, validate_after_apply: bool = True, rollback_on_failure: bool = True) -> bool:
        """Execute the transaction with all safety measures.
        
        Args:
            validate_after_apply: Whether to validate files after applying changes
            rollback_on_failure: Whether to automatically rollback on validation failure
            
        Returns:
            True if transaction completed successfully, False otherwise
        """
        try:
            # 1. Analyze impact
            await self._analyze_impact()
            
            # 2. Create backups
            await self._create_backups()
            
            # 3. Apply operations
            await self._apply_operations()
            
            # 4. Validate results (if requested)
            if validate_after_apply:
                validation_success = await self._validate_results()
                if not validation_success and rollback_on_failure:
                    await self._rollback()
                    return False
            
            # 5. Mark as completed
            self.state = TransactionState.COMPLETED
            return True
            
        except Exception as e:
            self.error_message = str(e)
            self.state = TransactionState.FAILED
            
            if rollback_on_failure:
                try:
                    await self._rollback()
                except Exception as rollback_error:
                    self.error_message += f" | Rollback failed: {rollback_error}"
            
            return False
    
    async def rollback(self) -> bool:
        """Manually rollback the transaction."""
        return await self._rollback()
    
    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of the transaction."""
        return {
            "transaction_id": self.transaction_id,
            "state": self.state.value,
            "operations_count": len(self.operations),
            "operations_applied": sum(1 for op in self.operations if op.applied),
            "operations_validated": sum(1 for op in self.operations if op.validated),
            "error_message": self.error_message,
            "impact_analyses": {
                file_path: {
                    "risk_level": analysis.risk_level,
                    "affected_files_count": len(analysis.directly_affected_files) + len(analysis.indirectly_affected_files)
                }
                for file_path, analysis in self.impact_analyses.items()
            },
            "validation_results": {
                file_path: {
                    "is_valid": result.is_valid,
                    "error_count": len(result.errors),
                    "warning_count": len(result.warnings)
                }
                for file_path, result in self.validation_results.items()
            }
        }
    
    async def _analyze_impact(self) -> None:
        """Analyze the impact of all operations in the transaction."""
        self.state = TransactionState.ANALYZING
        
        file_paths = [op.file_path for op in self.operations]
        
        # Perform batch impact analysis
        self.impact_analyses = await self.impact_analyzer.analyze_batch_modification_impact(
            file_paths, 
            operation_type="batch"
        )
        
        # Check for high-risk operations
        high_risk_files = [
            file_path for file_path, analysis in self.impact_analyses.items()
            if analysis.risk_level in ["high", "critical"]
        ]
        
        if high_risk_files:
            print(f"Warning: High-risk operations detected for files: {high_risk_files}")
    
    async def _create_backups(self) -> None:
        """Create backups for all files that will be modified."""
        self.state = TransactionState.BACKING_UP
        
        files_to_backup = []
        
        for operation in self.operations:
            file_path = Path(operation.file_path)
            
            # Only backup existing files for modify/delete operations
            if operation.operation_type in ["modify", "delete"] and file_path.exists():
                files_to_backup.append(operation.file_path)
        
        if files_to_backup:
            # Create batch backup
            backup_metadata_list = self.backup_manager.create_batch_backup(
                files_to_backup,
                f"Transaction {self.transaction_id}"
            )
            
            # Store backup metadata in operations
            backup_map = {bm.original_path: bm for bm in backup_metadata_list}
            
            for operation in self.operations:
                if operation.file_path in backup_map:
                    operation.backup_metadata = backup_map[operation.file_path]
            
            # Store for rollback
            self.rollback_data = backup_metadata_list
    
    async def _apply_operations(self) -> None:
        """Apply all operations in the transaction."""
        self.state = TransactionState.APPLYING
        
        for operation in self.operations:
            try:
                await self._apply_single_operation(operation)
                operation.applied = True
            except Exception as e:
                raise Exception(f"Failed to apply operation on {operation.file_path}: {e}")
    
    async def _apply_single_operation(self, operation: EditOperation) -> None:
        """Apply a single file operation."""
        file_path = Path(operation.file_path)
        
        if operation.operation_type == "create":
            # Create new file
            file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(operation.content or "")
                
        elif operation.operation_type == "modify":
            # Modify existing file
            if not file_path.exists():
                raise FileNotFoundError(f"Cannot modify non-existent file: {file_path}")
            
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(operation.content or "")
                
        elif operation.operation_type == "delete":
            # Delete file
            if file_path.exists():
                file_path.unlink()
            else:
                print(f"Warning: Attempted to delete non-existent file: {file_path}")
        
        else:
            raise ValueError(f"Unknown operation type: {operation.operation_type}")
    
    async def _validate_results(self) -> bool:
        """Validate all modified files."""
        self.state = TransactionState.VALIDATING
        
        files_to_validate = []
        
        for operation in self.operations:
            if operation.applied and operation.operation_type in ["create", "modify"]:
                # Only validate files that still exist after operations
                if Path(operation.file_path).exists():
                    files_to_validate.append(operation.file_path)
        
        if not files_to_validate:
            return True
        
        # Perform batch validation
        self.validation_results = self.validation_engine.validate_files(files_to_validate)
        
        # Update operation validation status
        for operation in self.operations:
            if operation.file_path in self.validation_results:
                result = self.validation_results[operation.file_path]
                operation.validated = result.is_valid
        
        # Check if all validations passed
        validation_success = all(
            result.is_valid for result in self.validation_results.values()
        )
        
        if not validation_success:
            error_details = []
            for file_path, result in self.validation_results.items():
                if not result.is_valid:
                    error_details.append(f"{file_path}: {', '.join(result.errors)}")
            
            self.error_message = f"Validation failed: {'; '.join(error_details)}"
        
        return validation_success
    
    async def _rollback(self) -> bool:
        """Rollback all changes made in the transaction."""
        if not self.rollback_data:
            print("No rollback data available")
            return True
        
        try:
            # Restore all backed up files
            restoration_results = self.backup_manager.restore_batch_backup(self.rollback_data)
            
            # Check restoration results
            failed_restorations = [
                file_path for file_path, success in restoration_results.items()
                if not success
            ]
            
            if failed_restorations:
                self.error_message += f" | Failed to restore files: {failed_restorations}"
                self.state = TransactionState.FAILED
                return False
            
            # Remove any files that were created (and don't have backups)
            for operation in self.operations:
                if operation.operation_type == "create" and operation.applied and not operation.backup_metadata:
                    try:
                        created_file = Path(operation.file_path)
                        if created_file.exists():
                            created_file.unlink()
                    except Exception as e:
                        print(f"Warning: Could not remove created file {operation.file_path}: {e}")
            
            self.state = TransactionState.ROLLED_BACK
            return True
            
        except Exception as e:
            self.error_message += f" | Rollback error: {e}"
            self.state = TransactionState.FAILED
            return False
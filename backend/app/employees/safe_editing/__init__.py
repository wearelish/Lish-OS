"""PHASE 3 - Safe File Editing System

This module implements safe file editing with comprehensive backup and validation.

Components:
- SafeEditingEngine: Main orchestrator for safe file operations
- BackupManager: Creates and manages file backups 
- ValidationEngine: Validates syntax, imports, and formatting
- ImpactAnalyzer: Predicts modification impact using knowledge graph
- EditTransaction: Manages atomic edit operations with rollback
"""

from app.employees.safe_editing.backup_manager import BackupManager
from app.employees.safe_editing.edit_transaction import EditTransaction
from app.employees.safe_editing.impact_analyzer import ImpactAnalyzer
from app.employees.safe_editing.safe_editing_engine import SafeEditingEngine
from app.employees.safe_editing.validation_engine import ValidationEngine

__all__ = [
    "SafeEditingEngine",
    "BackupManager", 
    "ValidationEngine",
    "ImpactAnalyzer",
    "EditTransaction",
]
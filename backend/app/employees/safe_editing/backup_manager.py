"""Backup Manager for safe file editing operations."""

import json
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class BackupMetadata(BaseModel):
    """Metadata for a file backup."""
    
    original_path: str
    backup_path: str
    timestamp: datetime
    operation: str
    checksum: str
    file_size: int


class BackupManager:
    """Manages file backups for safe editing operations."""
    
    def __init__(self, workspace_root: str, backup_root: Optional[str] = None):
        self.workspace_root = Path(workspace_root)
        self.backup_root = Path(backup_root) if backup_root else Path(tempfile.gettempdir()) / "lish_backups"
        self.backup_root.mkdir(parents=True, exist_ok=True)
        
    def create_backup(self, file_path: str, operation: str) -> BackupMetadata:
        """Create a backup of the specified file.
        
        Args:
            file_path: Path to the file to backup
            operation: Description of the operation being performed
            
        Returns:
            BackupMetadata containing backup information
            
        Raises:
            FileNotFoundError: If the source file doesn't exist
            PermissionError: If backup cannot be created
        """
        source_path = Path(file_path)
        if not source_path.exists():
            raise FileNotFoundError(f"Cannot backup non-existent file: {file_path}")
        
        # Create timestamp-based backup directory
        timestamp = datetime.now(timezone.utc)
        backup_dir = self.backup_root / timestamp.strftime("%Y%m%d_%H%M%S_%f")
        backup_dir.mkdir(parents=True, exist_ok=True)
        
        # Create backup file path preserving directory structure
        relative_path = source_path.relative_to(self.workspace_root) if source_path.is_absolute() else source_path
        backup_file = backup_dir / relative_path
        backup_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Copy file
        shutil.copy2(source_path, backup_file)
        
        # Calculate checksum
        checksum = self._calculate_checksum(source_path)
        
        metadata = BackupMetadata(
            original_path=str(source_path),
            backup_path=str(backup_file),
            timestamp=timestamp,
            operation=operation,
            checksum=checksum,
            file_size=source_path.stat().st_size
        )
        
        # Save metadata
        metadata_file = backup_dir / "metadata.json"
        with open(metadata_file, "w") as f:
            json.dump(metadata.model_dump(mode='json'), f, indent=2, default=str)
            
        return metadata
    
    def create_batch_backup(self, file_paths: List[str], operation: str) -> List[BackupMetadata]:
        """Create backups for multiple files in a single operation.
        
        Args:
            file_paths: List of file paths to backup
            operation: Description of the operation being performed
            
        Returns:
            List of BackupMetadata for each backed up file
        """
        backups = []
        
        # Create shared timestamp directory for batch operation
        timestamp = datetime.now(timezone.utc)
        batch_dir = self.backup_root / f"batch_{timestamp.strftime('%Y%m%d_%H%M%S_%f')}"
        batch_dir.mkdir(parents=True, exist_ok=True)
        
        for file_path in file_paths:
            try:
                source_path = Path(file_path)
                if not source_path.exists():
                    continue  # Skip non-existent files in batch mode
                
                # Create backup within batch directory
                relative_path = source_path.relative_to(self.workspace_root) if source_path.is_absolute() else source_path
                backup_file = batch_dir / relative_path
                backup_file.parent.mkdir(parents=True, exist_ok=True)
                
                shutil.copy2(source_path, backup_file)
                checksum = self._calculate_checksum(source_path)
                
                metadata = BackupMetadata(
                    original_path=str(source_path),
                    backup_path=str(backup_file),
                    timestamp=timestamp,
                    operation=f"batch: {operation}",
                    checksum=checksum,
                    file_size=source_path.stat().st_size
                )
                
                backups.append(metadata)
                
            except Exception as e:
                # Log error but continue with other files
                print(f"Warning: Failed to backup {file_path}: {e}")
        
        # Save batch metadata
        batch_metadata_file = batch_dir / "batch_metadata.json"
        with open(batch_metadata_file, "w") as f:
            json.dump([backup.model_dump(mode='json') for backup in backups], f, indent=2, default=str)
            
        return backups
    
    def restore_backup(self, backup_metadata: BackupMetadata) -> bool:
        """Restore a file from backup.
        
        Args:
            backup_metadata: Metadata of the backup to restore
            
        Returns:
            True if restoration was successful, False otherwise
        """
        try:
            backup_path = Path(backup_metadata.backup_path)
            original_path = Path(backup_metadata.original_path)
            
            if not backup_path.exists():
                print(f"Error: Backup file not found: {backup_path}")
                return False
            
            # Verify backup integrity
            if not self._verify_backup_integrity(backup_metadata):
                print(f"Error: Backup integrity check failed for {backup_path}")
                return False
            
            # Ensure target directory exists
            original_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Restore file
            shutil.copy2(backup_path, original_path)
            
            # Verify restoration
            restored_checksum = self._calculate_checksum(original_path)
            if restored_checksum != backup_metadata.checksum:
                print(f"Warning: Checksum mismatch after restoration for {original_path}")
                return False
                
            return True
            
        except Exception as e:
            print(f"Error restoring backup {backup_metadata.backup_path}: {e}")
            return False
    
    def restore_batch_backup(self, backup_metadata_list: List[BackupMetadata]) -> Dict[str, bool]:
        """Restore multiple files from backup.
        
        Args:
            backup_metadata_list: List of backup metadata to restore
            
        Returns:
            Dictionary mapping file paths to restoration success status
        """
        results = {}
        
        for backup_metadata in backup_metadata_list:
            file_path = backup_metadata.original_path
            results[file_path] = self.restore_backup(backup_metadata)
            
        return results
    
    def cleanup_old_backups(self, max_age_hours: int = 24) -> int:
        """Clean up old backup files.
        
        Args:
            max_age_hours: Maximum age of backups to keep in hours
            
        Returns:
            Number of backup directories cleaned up
        """
        cleaned_count = 0
        current_time = time.time()
        max_age_seconds = max_age_hours * 3600
        
        for backup_dir in self.backup_root.iterdir():
            if backup_dir.is_dir():
                dir_age = current_time - backup_dir.stat().st_mtime
                if dir_age > max_age_seconds:
                    try:
                        shutil.rmtree(backup_dir)
                        cleaned_count += 1
                    except Exception as e:
                        print(f"Warning: Failed to clean up backup directory {backup_dir}: {e}")
        
        return cleaned_count
    
    def _calculate_checksum(self, file_path: Path) -> str:
        """Calculate SHA-256 checksum of a file."""
        import hashlib
        
        hash_sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_sha256.update(chunk)
        return hash_sha256.hexdigest()
    
    def _verify_backup_integrity(self, backup_metadata: BackupMetadata) -> bool:
        """Verify the integrity of a backup file."""
        backup_path = Path(backup_metadata.backup_path)
        
        if not backup_path.exists():
            return False
        
        # Check file size
        current_size = backup_path.stat().st_size
        if current_size != backup_metadata.file_size:
            return False
        
        # Check checksum
        current_checksum = self._calculate_checksum(backup_path)
        return current_checksum == backup_metadata.checksum
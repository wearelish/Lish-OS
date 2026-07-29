"""Repository Intelligence package.

Exports the six top-level analyzer classes plus the convenience
``analyze_repository`` coroutine used by the API layer.
"""

from app.repository.analyzer import RepositoryAnalyzer
from app.repository.architecture_analyzer import ArchitectureAnalyzer
from app.repository.dependency_analyzer import DependencyAnalyzer
from app.repository.file_analyzer import FileAnalyzer
from app.repository.framework_detector import FrameworkDetector
from app.repository.summary_generator import ProjectSummaryGenerator

__all__ = [
    "RepositoryAnalyzer",
    "FileAnalyzer",
    "DependencyAnalyzer",
    "ArchitectureAnalyzer",
    "FrameworkDetector",
    "ProjectSummaryGenerator",
]

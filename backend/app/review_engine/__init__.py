"""Review Engine package — Autonomous Review Engine (Sprint 20).

Public API::

    from app.review_engine import (
        # Manager (primary integration point)
        ReviewEngineManager,

        # Sub-components (injectable for testing)
        ReviewParser,
        CIAnalyzer,
        RecommendationEngine,
        ReportBuilder,

        # Models
        ReviewComment,
        ReviewDecision,
        ReviewSummary,
        CIJob,
        CIResult,
        FailureClassification,
        Recommendation,
        ReviewReport,

        # Enums
        OverallStatus,
        Severity,
        ReviewDecisionState,
        FailureCategory,
        CIStatus,
        RecommendationCategory,

        # Exceptions
        ReviewEngineError,
        ReviewNotFoundError,
        ReviewDataError,
        CIDataError,
        CITimeoutError,
        ReviewAnalysisError,
        ReviewEngineUnavailableError,
    )

Safety
------
The Review Engine is **read-only**.  It analyses pull requests and
generates reports.  It will never modify GitHub state, merge PRs,
approve reviews, or push code.
"""

from app.review_engine.ci_analyzer import CIAnalyzer
from app.review_engine.exceptions import (
    CIDataError,
    CITimeoutError,
    ReviewAnalysisError,
    ReviewDataError,
    ReviewEngineError,
    ReviewEngineUnavailableError,
    ReviewNotFoundError,
)
from app.review_engine.models import (
    CIJob,
    CIResult,
    CIStatus,
    FailureCategory,
    FailureClassification,
    OverallStatus,
    Recommendation,
    RecommendationCategory,
    ReviewComment,
    ReviewDecision,
    ReviewDecisionState,
    ReviewReport,
    ReviewSummary,
    Severity,
)
from app.review_engine.recommendation_engine import RecommendationEngine
from app.review_engine.report_builder import ReportBuilder
from app.review_engine.review_manager import ReviewEngineManager
from app.review_engine.review_parser import ReviewParser

__all__ = [
    # Manager
    "ReviewEngineManager",
    # Sub-components
    "ReviewParser",
    "CIAnalyzer",
    "RecommendationEngine",
    "ReportBuilder",
    # Models
    "ReviewComment",
    "ReviewDecision",
    "ReviewSummary",
    "CIJob",
    "CIResult",
    "FailureClassification",
    "Recommendation",
    "ReviewReport",
    # Enums
    "OverallStatus",
    "Severity",
    "ReviewDecisionState",
    "FailureCategory",
    "CIStatus",
    "RecommendationCategory",
    # Exceptions
    "ReviewEngineError",
    "ReviewNotFoundError",
    "ReviewDataError",
    "CIDataError",
    "CITimeoutError",
    "ReviewAnalysisError",
    "ReviewEngineUnavailableError",
]

"""Impact Analyzer for predicting modification impact using the knowledge graph."""

from typing import Any, Dict, List, Optional, Set
from pathlib import Path

from pydantic import BaseModel

# Import knowledge graph components from PHASE 1
from app.repository.knowledge_graph import KnowledgeGraphBuilder, KnowledgeGraphQueryEngine


class ImpactAnalysis(BaseModel):
    """Result of impact analysis for a file modification."""
    
    target_file: str
    directly_affected_files: List[str] = []
    indirectly_affected_files: List[str] = []
    potential_breaking_changes: List[str] = []
    risk_level: str = "low"  # low, medium, high, critical
    estimated_test_files: List[str] = []
    architecture_violations: List[str] = []
    circular_dependency_risk: bool = False
    suggested_modification_order: List[str] = []


class ImpactAnalyzer:
    """Analyzes the potential impact of file modifications using the knowledge graph."""
    
    def __init__(self, workspace_root: str, knowledge_graph_builder: Optional[KnowledgeGraphBuilder] = None):
        self.workspace_root = Path(workspace_root)
        self.knowledge_graph_builder = knowledge_graph_builder or KnowledgeGraphBuilder(workspace_root)
        self.query_engine: Optional[KnowledgeGraphQueryEngine] = None
        
    async def analyze_modification_impact(self, file_path: str, operation_type: str = "modify") -> ImpactAnalysis:
        """Analyze the impact of modifying a specific file.
        
        Args:
            file_path: Path to the file being modified
            operation_type: Type of operation (create, modify, delete)
            
        Returns:
            ImpactAnalysis with detailed impact information
        """
        # Ensure knowledge graph is built and query engine is available
        if self.query_engine is None:
            await self._initialize_knowledge_graph()
        
        if self.query_engine is None:
            # Fallback to basic analysis if knowledge graph is not available
            return self._basic_impact_analysis(file_path, operation_type)
        
        target_file = str(Path(file_path))
        
        # Get impact analysis from knowledge graph
        impact_result = await self.query_engine.analyze_change_impact([target_file])
        
        # Determine risk level based on impact
        risk_level = self._calculate_risk_level(impact_result, operation_type)
        
        # Identify test files
        test_files = self._find_related_test_files(target_file)
        
        # Check for architecture violations
        violations = self._check_architecture_violations(target_file, impact_result)
        
        # Analyze circular dependency risk
        circular_risk = self._analyze_circular_dependency_risk(target_file, impact_result)
        
        # Suggest modification order
        modification_order = self._suggest_modification_order(target_file, impact_result)
        
        return ImpactAnalysis(
            target_file=target_file,
            directly_affected_files=impact_result.get("directly_affected", []),
            indirectly_affected_files=impact_result.get("indirectly_affected", []),
            potential_breaking_changes=impact_result.get("potential_breaking_changes", []),
            risk_level=risk_level,
            estimated_test_files=test_files,
            architecture_violations=violations,
            circular_dependency_risk=circular_risk,
            suggested_modification_order=modification_order
        )
    
    async def analyze_batch_modification_impact(self, file_paths: List[str], operation_type: str = "modify") -> Dict[str, ImpactAnalysis]:
        """Analyze the impact of modifying multiple files.
        
        Args:
            file_paths: List of file paths being modified
            operation_type: Type of operation (create, modify, delete)
            
        Returns:
            Dictionary mapping file paths to their impact analyses
        """
        results = {}
        
        # Ensure knowledge graph is initialized
        if self.query_engine is None:
            await self._initialize_knowledge_graph()
        
        # Analyze cross-file interactions for batch modifications
        batch_impact = await self._analyze_batch_interactions(file_paths)
        
        for file_path in file_paths:
            individual_impact = await self.analyze_modification_impact(file_path, operation_type)
            
            # Enhance with batch-specific information
            individual_impact.indirectly_affected_files.extend(
                batch_impact.get(file_path, {}).get("cross_file_effects", [])
            )
            
            # Update risk level if batch operations increase risk
            if batch_impact.get(file_path, {}).get("elevated_risk", False):
                individual_impact.risk_level = self._elevate_risk_level(individual_impact.risk_level)
            
            results[file_path] = individual_impact
        
        return results
    
    async def get_safe_modification_zones(self) -> List[str]:
        """Identify files that are safe to modify with minimal impact.
        
        Returns:
            List of file paths that are in safe modification zones
        """
        if self.query_engine is None:
            await self._initialize_knowledge_graph()
        
        if self.query_engine is None:
            return []
        
        try:
            safe_zones = await self.query_engine.get_safe_modification_zones()
            return safe_zones.get("safe_files", [])
        except Exception as e:
            print(f"Warning: Could not identify safe modification zones: {e}")
            return []
    
    async def _initialize_knowledge_graph(self) -> None:
        """Initialize the knowledge graph for the workspace."""
        try:
            # Build knowledge graph for the workspace
            knowledge_graph = await self.knowledge_graph_builder.build_knowledge_graph(str(self.workspace_root))
            
            # Create query engine
            self.query_engine = KnowledgeGraphQueryEngine(knowledge_graph)
            
        except Exception as e:
            print(f"Warning: Could not initialize knowledge graph: {e}")
            self.query_engine = None
    
    def _basic_impact_analysis(self, file_path: str, operation_type: str) -> ImpactAnalysis:
        """Perform basic impact analysis without knowledge graph."""
        # Simple heuristic-based analysis
        file_path = Path(file_path)
        
        risk_level = "low"
        
        # Higher risk for certain file types or locations
        if any(pattern in str(file_path).lower() for pattern in ["__init__.py", "main.py", "app.py", "settings.py"]):
            risk_level = "medium"
        
        if any(pattern in str(file_path).lower() for pattern in ["config", "database", "migration"]):
            risk_level = "high"
        
        if operation_type == "delete":
            risk_level = self._elevate_risk_level(risk_level)
        
        return ImpactAnalysis(
            target_file=str(file_path),
            risk_level=risk_level,
            estimated_test_files=self._find_related_test_files(str(file_path))
        )
    
    def _calculate_risk_level(self, impact_result: Dict[str, Any], operation_type: str) -> str:
        """Calculate risk level based on impact analysis results."""
        directly_affected = len(impact_result.get("directly_affected", []))
        indirectly_affected = len(impact_result.get("indirectly_affected", []))
        breaking_changes = len(impact_result.get("potential_breaking_changes", []))
        
        # Base risk calculation
        total_affected = directly_affected + indirectly_affected * 0.5
        
        if breaking_changes > 0:
            risk_level = "high"
        elif total_affected > 20:
            risk_level = "high"
        elif total_affected > 10:
            risk_level = "medium"
        elif total_affected > 3:
            risk_level = "low"
        else:
            risk_level = "minimal"
        
        # Adjust for operation type
        if operation_type == "delete":
            risk_level = self._elevate_risk_level(risk_level)
        elif operation_type == "create":
            risk_level = self._lower_risk_level(risk_level)
        
        return risk_level
    
    def _find_related_test_files(self, file_path: str) -> List[str]:
        """Find test files that might be related to the target file."""
        file_path = Path(file_path)
        test_files = []
        
        # Common test file patterns
        test_patterns = [
            f"test_{file_path.stem}.py",
            f"{file_path.stem}_test.py",
            f"tests/test_{file_path.stem}.py",
            f"test/test_{file_path.stem}.py",
            f"{file_path.stem}.test.ts",
            f"{file_path.stem}.test.js",
            f"{file_path.stem}.spec.ts",
            f"{file_path.stem}.spec.js"
        ]
        
        workspace_root = self.workspace_root
        
        for pattern in test_patterns:
            potential_test = workspace_root / pattern
            if potential_test.exists():
                test_files.append(str(potential_test))
        
        return test_files
    
    def _check_architecture_violations(self, target_file: str, impact_result: Dict[str, Any]) -> List[str]:
        """Check for potential architecture violations."""
        violations = []
        
        # Extract violations from impact result if available
        arch_violations = impact_result.get("architecture_violations", [])
        if arch_violations:
            violations.extend([str(v) for v in arch_violations])
        
        return violations
    
    def _analyze_circular_dependency_risk(self, target_file: str, impact_result: Dict[str, Any]) -> bool:
        """Analyze if the modification might introduce circular dependencies."""
        return impact_result.get("circular_dependency_risk", False)
    
    def _suggest_modification_order(self, target_file: str, impact_result: Dict[str, Any]) -> List[str]:
        """Suggest the order in which files should be modified to minimize risk."""
        # Start with the target file
        order = [target_file]
        
        # Add directly affected files
        directly_affected = impact_result.get("directly_affected", [])
        order.extend(directly_affected)
        
        # Add indirectly affected files
        indirectly_affected = impact_result.get("indirectly_affected", [])
        order.extend(indirectly_affected)
        
        # Remove duplicates while preserving order
        seen = set()
        unique_order = []
        for file_path in order:
            if file_path not in seen:
                seen.add(file_path)
                unique_order.append(file_path)
        
        return unique_order
    
    async def _analyze_batch_interactions(self, file_paths: List[str]) -> Dict[str, Dict[str, Any]]:
        """Analyze interactions between files in a batch modification."""
        interactions = {}
        
        for file_path in file_paths:
            interactions[file_path] = {
                "cross_file_effects": [],
                "elevated_risk": False
            }
            
            # Check if this file affects other files in the batch
            if self.query_engine:
                try:
                    impact_result = await self.query_engine.analyze_change_impact([file_path])
                    affected = impact_result.get("directly_affected", []) + impact_result.get("indirectly_affected", [])
                    
                    # Check for overlap with other files in the batch
                    cross_effects = [f for f in affected if f in file_paths and f != file_path]
                    if cross_effects:
                        interactions[file_path]["cross_file_effects"] = cross_effects
                        interactions[file_path]["elevated_risk"] = True
                except Exception as e:
                    print(f"Warning: Could not analyze batch interactions for {file_path}: {e}")
        
        return interactions
    
    def _elevate_risk_level(self, current_level: str) -> str:
        """Elevate risk level by one step."""
        levels = ["minimal", "low", "medium", "high", "critical"]
        try:
            current_index = levels.index(current_level)
            return levels[min(current_index + 1, len(levels) - 1)]
        except ValueError:
            return "medium"  # Default fallback
    
    def _lower_risk_level(self, current_level: str) -> str:
        """Lower risk level by one step."""
        levels = ["minimal", "low", "medium", "high", "critical"]
        try:
            current_index = levels.index(current_level)
            return levels[max(current_index - 1, 0)]
        except ValueError:
            return "low"  # Default fallback
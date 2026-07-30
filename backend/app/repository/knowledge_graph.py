"""Repository Knowledge Graph — comprehensive repository understanding system.

Builds an internal knowledge graph that connects:
- Files and their dependencies
- Modules and their relationships  
- Architecture layers and their interactions
- Ownership boundaries and responsibilities
- Quality metrics and risk patterns

This powers the autonomous engineering capabilities by providing
deep repository understanding for safe code modifications.

Design
------
The knowledge graph is built on top of the enhanced dependency analyzer
and provides query interfaces for:
- Impact analysis (what files will be affected by changes)
- Safe modification zones (areas that can be changed with low risk)
- Architecture compliance checking
- Unused code identification
- Circular dependency resolution
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class ModuleNode:
    """A node in the repository knowledge graph."""
    module_path: str
    file_path: str
    language: str
    ownership: str
    imports: list[str] = field(default_factory=list)
    imported_by: list[str] = field(default_factory=list)
    circular_deps: list[str] = field(default_factory=list)
    is_unused: bool = False
    is_entry_point: bool = False
    dependency_depth: int = 0
    fanin: int = 0
    fanout: int = 0
    architecture_layer: str | None = None
    risk_score: float = 0.0
    last_modified: str | None = None


@dataclass 
class ArchitectureBoundary:
    """Represents a boundary between architectural layers."""
    from_layer: str
    to_layer: str
    connection_count: int
    is_allowed: bool
    violations: list[str] = field(default_factory=list)


@dataclass
class RepositoryKnowledgeGraph:
    """Complete repository understanding for autonomous engineering."""
    root_path: str
    modules: dict[str, ModuleNode] = field(default_factory=dict)
    layers: dict[str, list[str]] = field(default_factory=dict)  # layer -> module paths
    boundaries: list[ArchitectureBoundary] = field(default_factory=list)
    entry_points: list[str] = field(default_factory=list)
    unused_modules: list[str] = field(default_factory=list)
    circular_groups: list[list[str]] = field(default_factory=list)
    ownership_map: dict[str, list[str]] = field(default_factory=dict)  # ownership -> modules
    high_risk_modules: list[str] = field(default_factory=list)
    

class KnowledgeGraphBuilder:
    """Builds and maintains the repository knowledge graph."""

    def __init__(self, repository_root: str):
        self.root_path = repository_root
        self.logger = logger.bind(root=repository_root)

    def build_knowledge_graph(
        self,
        dependency_nodes: list[dict[str, Any]],
        architecture_layers: list[dict[str, Any]],
        file_analysis: dict[str, Any],
    ) -> RepositoryKnowledgeGraph:
        """Build the complete knowledge graph from analysis results."""
        
        self.logger.info("Building repository knowledge graph")
        
        kg = RepositoryKnowledgeGraph(root_path=self.root_path)
        
        # Step 1: Create module nodes
        self._build_module_nodes(kg, dependency_nodes, file_analysis)
        
        # Step 2: Map architecture layers
        self._map_architecture_layers(kg, architecture_layers)
        
        # Step 3: Analyze boundaries and violations
        self._analyze_architecture_boundaries(kg)
        
        # Step 4: Identify patterns
        self._identify_circular_groups(kg)
        self._categorize_by_ownership(kg)
        self._calculate_risk_scores(kg)
        
        # Step 5: Build indexes for fast querying
        self._build_indexes(kg)
        
        self.logger.info(
            "Knowledge graph built",
            modules=len(kg.modules),
            layers=len(kg.layers),
            circular_groups=len(kg.circular_groups),
            unused=len(kg.unused_modules),
        )
        
        return kg

    def _build_module_nodes(
        self, 
        kg: RepositoryKnowledgeGraph, 
        dependency_nodes: list[dict[str, Any]],
        file_analysis: dict[str, Any]
    ) -> None:
        """Create ModuleNode objects from dependency analysis."""
        
        for dep_node in dependency_nodes:
            module = ModuleNode(
                module_path=dep_node["module"],
                file_path=dep_node["file_path"],
                language=self._detect_language_from_path(dep_node["file_path"]),
                ownership=dep_node.get("ownership", "general"),
                imports=dep_node.get("imports", []),
                imported_by=dep_node.get("imported_by", []),
                circular_deps=dep_node.get("circular_dependencies", []),
                is_unused=dep_node.get("is_unused", False),
                is_entry_point=dep_node.get("is_entry_point", False),
                dependency_depth=dep_node.get("dependency_depth", 0),
                fanin=dep_node.get("fanin", 0),
                fanout=dep_node.get("fanout", 0),
            )
            
            kg.modules[dep_node["file_path"]] = module
            
            # Track special categories
            if module.is_unused:
                kg.unused_modules.append(dep_node["file_path"])
            if module.is_entry_point:
                kg.entry_points.append(dep_node["file_path"])

    def _map_architecture_layers(
        self, 
        kg: RepositoryKnowledgeGraph, 
        architecture_layers: list[dict[str, Any]]
    ) -> None:
        """Map modules to their architecture layers."""
        
        for layer_info in architecture_layers:
            layer_name = layer_info["name"]
            file_paths = layer_info.get("file_paths", [])
            
            kg.layers[layer_name] = file_paths
            
            # Update module nodes with layer information
            for file_path in file_paths:
                if file_path in kg.modules:
                    kg.modules[file_path].architecture_layer = layer_name

    def _analyze_architecture_boundaries(self, kg: RepositoryKnowledgeGraph) -> None:
        """Analyze cross-layer dependencies and detect violations."""
        
        # Define allowed layer interactions (can be configured)
        ALLOWED_INTERACTIONS = {
            "controllers": ["services", "schemas", "models"],
            "routes": ["controllers", "services", "schemas"],
            "services": ["repositories", "models", "schemas", "utilities"],
            "repositories": ["models", "schemas", "utilities"],
            "models": ["utilities"],
            "schemas": ["utilities"],
            "utilities": [],
            "tests": ["controllers", "services", "repositories", "models", "schemas", "utilities"],
        }
        
        boundary_counts = {}
        
        for module in kg.modules.values():
            if not module.architecture_layer:
                continue
                
            for imported_module in module.imports:
                # Find the target module's layer
                target_layer = None
                for other_module in kg.modules.values():
                    if other_module.module_path == imported_module:
                        target_layer = other_module.architecture_layer
                        break
                
                if target_layer and target_layer != module.architecture_layer:
                    key = (module.architecture_layer, target_layer)
                    boundary_counts[key] = boundary_counts.get(key, 0) + 1
        
        # Create boundary objects
        for (from_layer, to_layer), count in boundary_counts.items():
            allowed = to_layer in ALLOWED_INTERACTIONS.get(from_layer, [])
            boundary = ArchitectureBoundary(
                from_layer=from_layer,
                to_layer=to_layer,
                connection_count=count,
                is_allowed=allowed,
            )
            
            if not allowed:
                # Find specific violations
                violations = []
                for module in kg.modules.values():
                    if module.architecture_layer == from_layer:
                        for imp in module.imports:
                            for other in kg.modules.values():
                                if (other.module_path == imp and 
                                    other.architecture_layer == to_layer):
                                    violations.append(f"{module.file_path} -> {other.file_path}")
                boundary.violations = violations[:10]  # Limit for readability
            
            kg.boundaries.append(boundary)

    def _identify_circular_groups(self, kg: RepositoryKnowledgeGraph) -> None:
        """Group modules that form circular dependency cycles."""
        
        processed = set()
        
        for module in kg.modules.values():
            if module.file_path in processed or not module.circular_deps:
                continue
                
            # Build connected component of circular dependencies
            group = set([module.file_path])
            to_process = set(module.circular_deps)
            
            while to_process:
                current = to_process.pop()
                if current in processed or current in group:
                    continue
                    
                group.add(current)
                if current in kg.modules:
                    to_process.update(kg.modules[current].circular_deps)
            
            if len(group) > 1:
                kg.circular_groups.append(list(group))
                processed.update(group)

    def _categorize_by_ownership(self, kg: RepositoryKnowledgeGraph) -> None:
        """Group modules by ownership for responsibility tracking."""
        
        for module in kg.modules.values():
            ownership = module.ownership
            if ownership not in kg.ownership_map:
                kg.ownership_map[ownership] = []
            kg.ownership_map[ownership].append(module.file_path)

    def _calculate_risk_scores(self, kg: RepositoryKnowledgeGraph) -> None:
        """Calculate risk scores for each module based on various factors."""
        
        for module in kg.modules.values():
            risk = 0.0
            
            # High fan-in/fan-out increases risk
            risk += min(module.fanin / 10.0, 1.0) * 0.3
            risk += min(module.fanout / 15.0, 1.0) * 0.2
            
            # Circular dependencies increase risk
            risk += min(len(module.circular_deps) / 5.0, 1.0) * 0.4
            
            # Deep dependency chains increase risk
            risk += min(module.dependency_depth / 8.0, 1.0) * 0.1
            
            module.risk_score = min(risk, 1.0)
            
            # Track high-risk modules (threshold can be tuned)
            if module.risk_score > 0.7:
                kg.high_risk_modules.append(module.file_path)

    def _build_indexes(self, kg: RepositoryKnowledgeGraph) -> None:
        """Build indexes for fast querying (in-memory for now)."""
        # Sort lists for consistent ordering
        kg.unused_modules.sort()
        kg.entry_points.sort()
        kg.high_risk_modules.sort()
        
        # Sort circular groups by size (largest first)
        kg.circular_groups.sort(key=len, reverse=True)

    def _detect_language_from_path(self, file_path: str) -> str:
        """Detect programming language from file extension."""
        ext = Path(file_path).suffix.lower()
        lang_map = {
            ".py": "Python",
            ".ts": "TypeScript", 
            ".tsx": "TypeScript",
            ".js": "JavaScript",
            ".jsx": "JavaScript", 
            ".go": "Go",
            ".rs": "Rust",
            ".java": "Java",
            ".kt": "Kotlin",
            ".rb": "Ruby",
            ".php": "PHP",
        }
        return lang_map.get(ext, "Unknown")


class KnowledgeGraphQueryEngine:
    """Query interface for the repository knowledge graph."""

    def __init__(self, knowledge_graph: RepositoryKnowledgeGraph):
        self.kg = knowledge_graph
        self.logger = logger.bind(root=knowledge_graph.root_path)

    def find_impact_zone(self, file_paths: list[str]) -> dict[str, Any]:
        """Find all files that could be impacted by changes to the given files."""
        
        impacted = set(file_paths)  # Start with the files being changed
        to_process = set(file_paths)
        
        # Follow dependency chains
        while to_process:
            current_file = to_process.pop()
            if current_file not in self.kg.modules:
                continue
                
            module = self.kg.modules[current_file]
            
            # Add all files that import this module
            for importing_module in module.imported_by:
                # Find the file path for this module
                for path, mod in self.kg.modules.items():
                    if mod.module_path == importing_module and path not in impacted:
                        impacted.add(path)
                        to_process.add(path)
                        break
        
        # Categorize impact
        impact_by_layer = {}
        impact_by_ownership = {}
        
        for file_path in impacted:
            if file_path in self.kg.modules:
                module = self.kg.modules[file_path]
                
                layer = module.architecture_layer or "unknown"
                if layer not in impact_by_layer:
                    impact_by_layer[layer] = []
                impact_by_layer[layer].append(file_path)
                
                ownership = module.ownership
                if ownership not in impact_by_ownership:
                    impact_by_ownership[ownership] = []
                impact_by_ownership[ownership].append(file_path)
        
        return {
            "total_impacted_files": len(impacted),
            "impacted_files": list(impacted),
            "impact_by_layer": impact_by_layer,
            "impact_by_ownership": impact_by_ownership,
            "high_risk_files": [f for f in impacted if f in self.kg.high_risk_modules],
        }

    def find_safe_modification_zones(self) -> dict[str, Any]:
        """Identify areas of the codebase that are safer to modify."""
        
        safe_modules = []
        
        for file_path, module in self.kg.modules.items():
            # Consider a module safe if:
            # 1. Low fan-in (few things depend on it)
            # 2. No circular dependencies
            # 3. Not in high-risk list
            # 4. Clear ownership boundary
            
            is_safe = (
                module.fanin <= 2 and
                not module.circular_deps and
                file_path not in self.kg.high_risk_modules and
                module.ownership != "general"
            )
            
            if is_safe:
                safe_modules.append({
                    "file_path": file_path,
                    "ownership": module.ownership,
                    "layer": module.architecture_layer,
                    "fanin": module.fanin,
                    "fanout": module.fanout,
                })
        
        return {
            "safe_modules": safe_modules,
            "count_by_ownership": self._count_by_field(safe_modules, "ownership"),
            "count_by_layer": self._count_by_field(safe_modules, "layer"),
        }

    def get_architectural_violations(self) -> list[dict[str, Any]]:
        """Get list of architectural boundary violations."""
        
        violations = []
        for boundary in self.kg.boundaries:
            if not boundary.is_allowed and boundary.violations:
                violations.append({
                    "from_layer": boundary.from_layer,
                    "to_layer": boundary.to_layer,
                    "violation_count": len(boundary.violations),
                    "violations": boundary.violations,
                })
        
        return violations

    def export_knowledge_graph(self) -> dict[str, Any]:
        """Export the complete knowledge graph as a serializable dict."""
        
        return {
            "root_path": self.kg.root_path,
            "summary": {
                "total_modules": len(self.kg.modules),
                "architecture_layers": len(self.kg.layers),
                "circular_groups": len(self.kg.circular_groups),
                "unused_modules": len(self.kg.unused_modules),
                "high_risk_modules": len(self.kg.high_risk_modules),
                "ownership_categories": len(self.kg.ownership_map),
            },
            "modules": {
                path: {
                    "module_path": mod.module_path,
                    "language": mod.language,
                    "ownership": mod.ownership,
                    "imports_count": len(mod.imports),
                    "imported_by_count": len(mod.imported_by),
                    "circular_deps_count": len(mod.circular_deps),
                    "is_unused": mod.is_unused,
                    "is_entry_point": mod.is_entry_point,
                    "dependency_depth": mod.dependency_depth,
                    "fanin": mod.fanin,
                    "fanout": mod.fanout,
                    "architecture_layer": mod.architecture_layer,
                    "risk_score": mod.risk_score,
                }
                for path, mod in self.kg.modules.items()
            },
            "circular_groups": self.kg.circular_groups,
            "unused_modules": self.kg.unused_modules,
            "high_risk_modules": self.kg.high_risk_modules,
            "ownership_distribution": {
                ownership: len(modules) 
                for ownership, modules in self.kg.ownership_map.items()
            },
            "architectural_violations": self.get_architectural_violations(),
        }

    def _count_by_field(self, items: list[dict], field: str) -> dict[str, int]:
        """Helper to count items by a specific field."""
        counts = {}
        for item in items:
            value = item.get(field, "unknown")
            counts[value] = counts.get(value, 0) + 1
        return counts
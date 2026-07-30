#!/usr/bin/env python3
"""
Test script to verify PHASE 1 - Repository Intelligence component imports and initialization
"""
import sys
import traceback
from pathlib import Path

def test_component_import(component_name, import_func):
    """Test if a component can be imported successfully"""
    try:
        result = import_func()
        print(f"✅ {component_name}: Import successful")
        return True, result
    except Exception as e:
        print(f"❌ {component_name}: Import failed - {e}")
        traceback.print_exc()
        return False, None

def main():
    """Test all PHASE 1 components"""
    print("=== PHASE 1 - Repository Intelligence Component Testing ===\n")
    
    results = {}
    
    # Test 1: File Analyzer
    def import_file_analyzer():
        from app.repository.file_analyzer import FileAnalyzer
        return FileAnalyzer()
    
    success, analyzer = test_component_import("FileAnalyzer", import_file_analyzer)
    results["FileAnalyzer"] = success
    
    # Test 2: Framework Detector
    def import_framework_detector():
        from app.repository.framework_detector import FrameworkDetector
        return FrameworkDetector()
    
    success, detector = test_component_import("FrameworkDetector", import_framework_detector)
    results["FrameworkDetector"] = success
    
    # Test 3: Dependency Analyzer
    def import_dependency_analyzer():
        from app.repository.dependency_analyzer import DependencyAnalyzer
        return DependencyAnalyzer()
    
    success, dep_analyzer = test_component_import("DependencyAnalyzer", import_dependency_analyzer)
    results["DependencyAnalyzer"] = success
    
    # Test 4: Architecture Analyzer
    def import_architecture_analyzer():
        from app.repository.architecture_analyzer import ArchitectureAnalyzer
        return ArchitectureAnalyzer()
    
    success, arch_analyzer = test_component_import("ArchitectureAnalyzer", import_architecture_analyzer)
    results["ArchitectureAnalyzer"] = success
    
    # Test 5: Summary Generator
    def import_summary_generator():
        from app.repository.summary_generator import ProjectSummaryGenerator
        return ProjectSummaryGenerator()
    
    success, summary_gen = test_component_import("ProjectSummaryGenerator", import_summary_generator)
    results["ProjectSummaryGenerator"] = success
    
    # Test 6: Knowledge Graph Builder
    def import_knowledge_graph():
        from app.repository.knowledge_graph import KnowledgeGraphBuilder
        return KnowledgeGraphBuilder("/tmp/test_repo")
    
    success, knowledge_graph = test_component_import("KnowledgeGraphBuilder", import_knowledge_graph)
    results["KnowledgeGraphBuilder"] = success
    
    # Test 7: Main Repository Analyzer
    def import_repository_analyzer():
        from app.repository.analyzer import RepositoryAnalyzer
        return RepositoryAnalyzer()
    
    success, repo_analyzer = test_component_import("RepositoryAnalyzer", import_repository_analyzer)
    results["RepositoryAnalyzer"] = success
    
    # Summary
    print(f"\n=== SUMMARY ===")
    successful = sum(results.values())
    total = len(results)
    print(f"Components successfully imported: {successful}/{total}")
    
    if successful == total:
        print("✅ ALL PHASE 1 COMPONENTS IMPORTED SUCCESSFULLY")
        return 0
    else:
        failed_components = [name for name, success in results.items() if not success]
        print(f"❌ FAILED COMPONENTS: {', '.join(failed_components)}")
        return 1

if __name__ == "__main__":
    sys.exit(main())
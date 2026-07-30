#!/usr/bin/env python3
"""
Test script to run repository analysis on the backend directory and capture actual output
"""
import sys
import json
from pathlib import Path

def main():
    """Run repository analysis and verify PHASE 1 fields are populated"""
    print("=== PHASE 1 - Repository Analysis Test ===\n")
    
    try:
        from app.repository.analyzer import RepositoryAnalyzer
        
        # Initialize analyzer
        analyzer = RepositoryAnalyzer()
        
        # Run analysis on the backend directory itself
        backend_path = str(Path(__file__).parent.absolute())
        print(f"Analyzing repository at: {backend_path}")
        
        # Run synchronous pipeline
        result = analyzer._analyse_sync(backend_path, True, 512, None)
        
        print(f"\n=== ANALYSIS RESULTS ===")
        
        # Verify key PHASE 1 fields
        required_fields = [
            'knowledge_graph', 
            'circular_dependencies', 
            'unused_files', 
            'ownership_distribution',
            'architectural_violations'
        ]
        
        missing_fields = []
        populated_fields = []
        
        for field in required_fields:
            if field in result:
                populated_fields.append(field)
                field_data = result[field]
                if isinstance(field_data, dict):
                    item_count = len(field_data)
                elif isinstance(field_data, list):
                    item_count = len(field_data)
                else:
                    item_count = "N/A"
                    
                print(f"✅ {field}: Present ({item_count} items)")
            else:
                missing_fields.append(field)
                print(f"❌ {field}: Missing")
        
        # Show sample data for key fields
        print(f"\n=== SAMPLE DATA ===")
        
        if 'knowledge_graph' in result:
            kg = result['knowledge_graph']
            print(f"Knowledge Graph Summary:")
            if 'summary' in kg:
                for key, value in kg['summary'].items():
                    print(f"  - {key}: {value}")
        
        if 'circular_dependencies' in result:
            circular = result['circular_dependencies']
            print(f"Circular Dependencies: {len(circular)} groups found")
            if circular:
                print(f"  - Largest group: {len(circular[0])} modules")
        
        if 'ownership_distribution' in result:
            ownership = result['ownership_distribution']
            print(f"Ownership Distribution:")
            for owner, count in ownership.items():
                print(f"  - {owner}: {count} modules")
        
        if 'architectural_violations' in result:
            violations = result['architectural_violations']
            print(f"Architectural Violations: {len(violations)} found")
            if violations:
                for v in violations[:3]:  # Show first 3
                    print(f"  - {v['from_layer']} -> {v['to_layer']}: {v['violation_count']} violations")
        
        # Overall summary
        print(f"\n=== SUMMARY ===")
        print(f"Required fields populated: {len(populated_fields)}/{len(required_fields)}")
        
        if missing_fields:
            print(f"❌ Missing fields: {', '.join(missing_fields)}")
            return 1
        else:
            print(f"✅ ALL REQUIRED PHASE 1 FIELDS POPULATED")
            
            # Show total analysis metrics
            print(f"\nRepository Analysis Metrics:")
            print(f"- Total files analyzed: {result.get('total_files', 'N/A')}")
            print(f"- Primary language: {result.get('primary_language', 'N/A')}")
            print(f"- Entry points: {len(result.get('entry_points', []))}")
            
            # Handle dependency_graph safely
            dep_graph = result.get('dependency_graph', [])
            if isinstance(dep_graph, list):
                print(f"- Dependencies: {len(dep_graph)}")
            elif isinstance(dep_graph, dict):
                print(f"- Dependencies: {len(dep_graph.get('nodes', []))}")
            else:
                print(f"- Dependencies: N/A")
            
            return 0
            
    except Exception as e:
        print(f"❌ Analysis failed: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(main())
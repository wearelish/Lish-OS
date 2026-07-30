#!/usr/bin/env python3
"""
End-to-End Task Routing Verification

This script demonstrates that the intelligent task routing system works correctly:
1. Simple coding requests → Direct to Developer (1 task)
2. Complex projects → Full workforce pipeline (multiple tasks)  
3. Other categories → Preserved behavior
"""

import sys
import os

# Add the backend directory to Python path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

from app.employees.planner import TaskPlanner


def test_simple_coding_routing():
    """Test that simple coding requests go directly to Developer."""
    print("🧪 Testing Simple Coding Routing")
    print("=" * 50)
    
    planner = TaskPlanner()
    simple_requests = [
        "Write a Python hello world program",
        "Create a simple function that adds two numbers", 
        "Make a basic calculator",
        "Write a simple Python function to validate email",
        "Create a basic class for a Person",
        "Make a quick script to parse JSON",
    ]
    
    all_passed = True
    for i, request in enumerate(simple_requests, 1):
        plan = planner.plan(request)
        category = plan.category
        task_count = len(plan.tasks)
        employee = plan.tasks[0].assigned_employee if plan.tasks else "None"
        
        expected_category = "simple_coding"
        expected_tasks = 1
        expected_employee = "developer"
        
        passed = (category == expected_category and 
                 task_count == expected_tasks and 
                 employee == expected_employee)
        
        status = "✅" if passed else "❌" 
        if not passed:
            all_passed = False
            
        print(f"  {status} Test {i}: '{request}'")
        print(f"       → Category: {category} (expected: {expected_category})")
        print(f"       → Tasks: {task_count} (expected: {expected_tasks})")
        print(f"       → Employee: {employee} (expected: {expected_employee})")
        print()
    
    return all_passed


def test_complex_project_routing():
    """Test that complex projects use the full workforce."""
    print("🏗️  Testing Complex Project Routing")
    print("=" * 50)
    
    planner = TaskPlanner()
    complex_requests = [
        "Build a scalable e-commerce platform",
        "Design and implement a microservices architecture", 
        "Create a comprehensive user management system",
        "Develop a production-ready API with authentication",
        "Build a distributed task processing system",
    ]
    
    all_passed = True
    for i, request in enumerate(complex_requests, 1):
        plan = planner.plan(request)
        category = plan.category
        task_count = len(plan.tasks)
        employees = [task.assigned_employee for task in plan.tasks]
        
        expected_category = "software_development"
        expected_min_tasks = 2
        required_employees = ["researcher", "developer", "ceo"]
        
        passed = (category == expected_category and 
                 task_count >= expected_min_tasks and
                 all(emp in employees for emp in required_employees))
        
        status = "✅" if passed else "❌"
        if not passed:
            all_passed = False
            
        print(f"  {status} Test {i}: '{request}'")
        print(f"       → Category: {category} (expected: {expected_category})")
        print(f"       → Tasks: {task_count} (expected: ≥{expected_min_tasks})")
        print(f"       → Pipeline: {' → '.join(employees)}")
        print()
    
    return all_passed


def test_preserved_categories():
    """Test that existing categories still work correctly.""" 
    print("🔄 Testing Preserved Categories")
    print("=" * 50)
    
    planner = TaskPlanner()
    category_tests = [
        ("Build a landing page for our product", "website"),
        ("Create a REST API for user management", "api"),
        ("Design a user interface for the mobile app", "ui"),
        ("Research competitor pricing strategies", "research"), 
        ("Create a marketing campaign for product launch", "marketing"),
        ("Something completely unknown and random", "unknown"),
    ]
    
    all_passed = True
    for i, (request, expected_category) in enumerate(category_tests, 1):
        plan = planner.plan(request)
        actual_category = plan.category
        
        passed = actual_category == expected_category
        status = "✅" if passed else "❌"
        if not passed:
            all_passed = False
            
        print(f"  {status} Test {i}: '{request}'")
        print(f"       → Category: {actual_category} (expected: {expected_category})")
        print()
    
    return all_passed


def test_key_examples():
    """Test the key examples from the original issue."""
    print("🎯 Testing Key Examples from Issue")
    print("=" * 50)
    
    planner = TaskPlanner()
    
    # Original issue example: should route directly to Developer
    simple_request = "Write a Python hello world program"
    plan = planner.plan(simple_request)
    
    print(f"📝 Simple Request: '{simple_request}'")
    print(f"   → Routing: {' → '.join([task.assigned_employee for task in plan.tasks])}")
    print(f"   → Tasks: {len(plan.tasks)} (Expected: 1)")
    print(f"   → Category: {plan.category}")
    
    simple_correct = (len(plan.tasks) == 1 and 
                     plan.tasks[0].assigned_employee == "developer" and
                     plan.category == "simple_coding")
    
    print()
    
    # Complex project: should use full workforce
    complex_request = "Build a scalable e-commerce platform"
    plan = planner.plan(complex_request)
    
    print(f"🏗️  Complex Request: '{complex_request}'")
    print(f"   → Routing: {' → '.join([task.assigned_employee for task in plan.tasks])}")
    print(f"   → Tasks: {len(plan.tasks)} (Expected: >1)")
    print(f"   → Category: {plan.category}")
    
    complex_correct = (len(plan.tasks) > 1 and 
                      "researcher" in [t.assigned_employee for t in plan.tasks] and
                      "developer" in [t.assigned_employee for t in plan.tasks] and
                      "ceo" in [t.assigned_employee for t in plan.tasks])
    
    return simple_correct and complex_correct


def main():
    """Run all routing tests and provide summary."""
    print("🚀 Task Routing System Verification")
    print("=" * 60)
    print()
    
    results = []
    
    # Run all test suites
    results.append(("Simple Coding Routing", test_simple_coding_routing()))
    print()
    
    results.append(("Complex Project Routing", test_complex_project_routing()))
    print()
    
    results.append(("Preserved Categories", test_preserved_categories()))
    print()
    
    results.append(("Key Examples", test_key_examples()))
    print()
    
    # Summary
    print("📊 SUMMARY")
    print("=" * 60)
    
    all_passed = True
    for test_name, passed in results:
        status = "✅ PASS" if passed else "❌ FAIL" 
        print(f"  {status} {test_name}")
        if not passed:
            all_passed = False
    
    print()
    if all_passed:
        print("🎉 ALL TESTS PASSED!")
        print()
        print("✅ The intelligent task routing system is working correctly:")
        print("   • Simple coding requests → Developer only")
        print("   • Complex projects → Full workforce pipeline") 
        print("   • Existing functionality → Preserved")
        print()
        print("🚀 Ready for deployment!")
    else:
        print("❌ SOME TESTS FAILED!")
        print("   Please review the failing cases above.")
    
    return 0 if all_passed else 1


if __name__ == "__main__":
    exit(main())
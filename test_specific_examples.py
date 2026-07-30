#!/usr/bin/env python3

"""Direct validation of the key requirements examples."""

import sys
sys.path.append('/Users/lish/Lish-OS/backend')

from app.employees.planner import TaskPlanner

def test_key_examples():
    """Test the exact examples from the requirements."""
    planner = TaskPlanner()
    
    print("🎯 Testing Exact Requirements Examples")
    print("=" * 60)
    
    # Test 1: Simple request should go to Developer only
    simple_goal = "Write a Python hello world program"
    simple_plan = planner.plan(simple_goal)
    
    print(f"\n📝 Example 1: '{simple_goal}'")
    print(f"   → Category: {simple_plan.category}")
    print(f"   → Tasks: {simple_plan.total_tasks}")
    print(f"   → Employee: {simple_plan.tasks[0].assigned_employee}")
    print(f"   ✅ Expected: 1 task to Developer → {'✅ CORRECT' if simple_plan.total_tasks == 1 and simple_plan.tasks[0].assigned_employee == 'developer' else '❌ WRONG'}")
    
    # Test 2: Complex request should use full workforce  
    complex_goal = "Build a scalable e-commerce platform"
    complex_plan = planner.plan(complex_goal)
    
    print(f"\n🏗️ Example 2: '{complex_goal}'")
    print(f"   → Category: {complex_plan.category}")
    print(f"   → Tasks: {complex_plan.total_tasks}")
    employees = [task.assigned_employee for task in complex_plan.tasks]
    print(f"   → Pipeline: {' → '.join(employees)}")
    print(f"   ✅ Expected: 4+ tasks, multi-stage → {'✅ CORRECT' if complex_plan.total_tasks >= 4 else '❌ WRONG'}")
    
    # Verification
    print(f"\n📊 VERIFICATION RESULTS")
    print("=" * 60)
    
    simple_correct = (simple_plan.total_tasks == 1 and 
                     simple_plan.tasks[0].assigned_employee == 'developer' and
                     simple_plan.category == 'simple_coding')
    
    complex_correct = (complex_plan.total_tasks >= 4 and 
                      complex_plan.category == 'software_development' and
                      'researcher' in employees and 'developer' in employees and 'ceo' in employees)
    
    print(f"✅ Simple routing working: {'YES' if simple_correct else 'NO'}")
    print(f"✅ Complex routing preserved: {'YES' if complex_correct else 'NO'}")
    print(f"✅ Requirements satisfied: {'YES' if simple_correct and complex_correct else 'NO'}")
    
    if simple_correct and complex_correct:
        print("\n🎉 SUCCESS: All requirements met!")
        return True
    else:
        print("\n❌ FAILURE: Requirements not met!")
        return False

if __name__ == "__main__":
    success = test_key_examples()
    sys.exit(0 if success else 1)
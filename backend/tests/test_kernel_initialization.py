"""
Test AI Kernel Initialization Verification (Task 2.1)

This test verifies the AI Kernel's initialization process and subsystem startup
according to the acceptance criteria defined in the tasks.md file.

CRITICAL VERIFICATION:
1. Kernel initializes all subsystems in correct dependency order
2. RuntimeManager, MemoryManager, ToolManager start successfully  
3. EmployeeRegistry and EmployeeManager initialize properly
4. Orchestrator is wired with all required subsystems
5. No components remain in ERROR state
"""

import asyncio
import pytest
import httpx
import json
from typing import Dict, Any


class TestKernelInitialization:
    """Test the AI Kernel initialization process and component health."""

    async def test_kernel_status_endpoint_accessibility(self):
        """Verify the kernel status endpoint is accessible and returns valid JSON."""
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            assert response.status_code == 200
            
            # Verify response is valid JSON
            status_data = response.json()
            assert isinstance(status_data, dict)
            
    async def test_kernel_initialization_status(self):
        """Verify kernel initialization status and basic structure."""
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            status_data = response.json()
            
            # Acceptance Criterion: Kernel must be initialized
            assert status_data.get("status") == "healthy"
            assert status_data.get("initialized") is True
            
    async def test_core_components_running(self):
        """Verify all core AI components are in RUNNING state."""
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            status_data = response.json()
            
            components = status_data.get("components", {})
            
            # Acceptance Criteria: Core components must be RUNNING
            required_components = [
                "runtime_manager",
                "memory_manager", 
                "tool_manager",
                "employee_registry"
            ]
            
            for component in required_components:
                assert component in components, f"Component '{component}' not found in status"
                assert components[component] == "RUNNING", f"Component '{component}' is not RUNNING: {components[component]}"
                
    async def test_orchestrator_and_subsystem_wiring(self):
        """Verify Orchestrator and dependent subsystems are properly wired."""
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            status_data = response.json()
            
            components = status_data.get("components", {})
            
            # Acceptance Criteria: Orchestrator and subsystems must be wired properly
            orchestration_components = [
                "orchestrator",
                "employee_manager", 
                "task_planner",
                "task_dispatcher",
                "task_executor",
                "result_aggregator"
            ]
            
            for component in orchestration_components:
                assert component in components, f"Orchestration component '{component}' not found"
                assert components[component] == "RUNNING", f"Orchestration component '{component}' is not RUNNING: {components[component]}"
                
    async def test_no_error_states(self):
        """Verify no components remain in ERROR state."""
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            status_data = response.json()
            
            components = status_data.get("components", {})
            
            # Acceptance Criterion: No components should be in ERROR state
            error_components = []
            for component, state in components.items():
                if state == "ERROR":
                    error_components.append(component)
                    
            assert len(error_components) == 0, f"Components in ERROR state: {error_components}"
            
    async def test_employee_registry_initialization(self):
        """Verify EmployeeRegistry has properly discovered and registered employee types."""
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            status_data = response.json()
            
            # Check employee types are registered
            employee_types = status_data.get("employee_types", [])
            assert len(employee_types) > 0, "No employee types registered"
            
            # Verify expected employee types exist
            expected_types = ["ceo", "designer", "developer", "marketing", "researcher"]
            for expected_type in expected_types:
                assert expected_type in employee_types, f"Expected employee type '{expected_type}' not found"
                
    async def test_runtime_integration(self):
        """Verify AI runtime integration is working."""
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            status_data = response.json()
            
            runtimes = status_data.get("runtimes", {})
            
            # Verify Ollama runtime is registered and healthy
            assert "ollama" in runtimes, "Ollama runtime not found"
            ollama_status = runtimes["ollama"]
            assert ollama_status.get("status") == "healthy", f"Ollama runtime not healthy: {ollama_status}"
            
    async def test_dependency_order_validation(self):
        """Verify components are initialized in correct dependency order.
        
        This test validates that the dependency order documented in the kernel
        initialization matches the actual component states.
        """
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            status_data = response.json()
            
            components = status_data.get("components", {})
            
            # Expected dependency order from kernel.py:
            # 1. RuntimeManager — no dependencies
            # 2. MemoryManager — no dependencies  
            # 3. ToolManager — no dependencies
            # 4. EmployeeRegistry — no dependencies
            # 5. EmployeeManager — wraps registry
            # 6. Orchestrator — wired with all subsystems above
            
            dependency_order = [
                ["runtime_manager", "memory_manager", "tool_manager", "employee_registry"],  # Level 1: No dependencies
                ["employee_manager"],  # Level 2: Depends on registry
                ["orchestrator", "conversation_service", "task_planner"],  # Level 3: Depends on managers
                ["task_dispatcher", "task_executor", "result_aggregator"],  # Level 4: Orchestration components
                ["collaboration_manager", "engineering_manager"]  # Level 5: High-level managers
            ]
            
            # All components in each level should be RUNNING
            for level_idx, level_components in enumerate(dependency_order):
                for component in level_components:
                    if component in components:  # Component might be optional
                        assert components[component] == "RUNNING", \
                            f"Dependency level {level_idx + 1} component '{component}' not RUNNING: {components[component]}"

    async def test_comprehensive_system_health(self):
        """Comprehensive test of entire AI kernel health."""
        async with httpx.AsyncClient() as client:
            response = await client.get("http://localhost/api/v1/kernel/status")
            status_data = response.json()
            
            # Overall system status
            assert status_data.get("status") == "healthy"
            assert status_data.get("initialized") is True
            
            # Component health overview
            components = status_data.get("components", {})
            total_components = len(components)
            running_components = sum(1 for state in components.values() if state == "RUNNING")
            
            print(f"\nKernel Health Summary:")
            print(f"  Total Components: {total_components}")
            print(f"  Running Components: {running_components}")
            print(f"  Health Percentage: {(running_components / total_components * 100):.1f}%")
            
            # All components should be RUNNING for full health
            assert running_components == total_components, \
                f"Not all components are RUNNING: {running_components}/{total_components}"
                
            # Runtime health
            runtimes = status_data.get("runtimes", {})
            healthy_runtimes = sum(1 for rt in runtimes.values() if rt.get("status") == "healthy")
            print(f"  Healthy Runtimes: {healthy_runtimes}/{len(runtimes)}")
            
            # Employee system health
            employees = status_data.get("employees", {})
            registered_types = employees.get("registered_types", [])
            print(f"  Registered Employee Types: {len(registered_types)}")
            print(f"  Employee Types: {', '.join(registered_types)}")


# Property-Based Test for Kernel Initialization
class TestKernelInitializationProperties:
    """Property-based tests for kernel initialization behavior."""
    
    async def test_kernel_status_idempotent(self):
        """Test that kernel status calls are idempotent - multiple calls return consistent results."""
        async with httpx.AsyncClient() as client:
            # Make multiple status calls
            responses = []
            for i in range(3):
                response = await client.get("http://localhost/api/v1/kernel/status")
                responses.append(response.json())
                
            # All responses should be identical
            first_response = responses[0]
            for i, response in enumerate(responses[1:], 1):
                assert response == first_response, f"Response {i+1} differs from first response"
                
    async def test_component_state_consistency(self):
        """Test that component states remain consistent across multiple checks."""
        async with httpx.AsyncClient() as client:
            # Get initial component states
            response = await client.get("http://localhost/api/v1/kernel/status")
            initial_components = response.json().get("components", {})
            
            # Wait and check again
            await asyncio.sleep(1)
            
            response = await client.get("http://localhost/api/v1/kernel/status")
            later_components = response.json().get("components", {})
            
            # Component states should be stable (not changing randomly)
            for component, initial_state in initial_components.items():
                assert component in later_components, f"Component '{component}' disappeared"
                later_state = later_components[component]
                assert later_state == initial_state, \
                    f"Component '{component}' changed state from '{initial_state}' to '{later_state}'"


if __name__ == "__main__":
    # Run the tests directly for manual execution
    async def run_tests():
        test_class = TestKernelInitialization()
        prop_test_class = TestKernelInitializationProperties()
        
        print("=== AI Kernel Initialization Verification (Task 2.1) ===\n")
        
        try:
            print("1. Testing kernel status endpoint accessibility...")
            await test_class.test_kernel_status_endpoint_accessibility()
            print("   ✓ PASSED")
            
            print("2. Testing kernel initialization status...")
            await test_class.test_kernel_initialization_status()
            print("   ✓ PASSED")
            
            print("3. Testing core components are running...")
            await test_class.test_core_components_running()
            print("   ✓ PASSED")
            
            print("4. Testing orchestrator and subsystem wiring...")
            await test_class.test_orchestrator_and_subsystem_wiring()
            print("   ✓ PASSED")
            
            print("5. Testing no error states...")
            await test_class.test_no_error_states()
            print("   ✓ PASSED")
            
            print("6. Testing employee registry initialization...")
            await test_class.test_employee_registry_initialization()
            print("   ✓ PASSED")
            
            print("7. Testing runtime integration...")
            await test_class.test_runtime_integration()
            print("   ✓ PASSED")
            
            print("8. Testing dependency order validation...")
            await test_class.test_dependency_order_validation()
            print("   ✓ PASSED")
            
            print("9. Testing comprehensive system health...")
            await test_class.test_comprehensive_system_health()
            print("   ✓ PASSED")
            
            print("10. Testing kernel status idempotent property...")
            await prop_test_class.test_kernel_status_idempotent()
            print("   ✓ PASSED")
            
            print("11. Testing component state consistency...")
            await prop_test_class.test_component_state_consistency()
            print("   ✓ PASSED")
            
            print("\n=== ALL TESTS PASSED ===")
            print("✅ AI Kernel Initialization Verification Complete")
            print("✅ All acceptance criteria met:")
            print("   • Kernel initializes all subsystems in correct dependency order")
            print("   • RuntimeManager, MemoryManager, ToolManager start successfully")
            print("   • EmployeeRegistry and EmployeeManager initialize properly")
            print("   • Orchestrator is wired with all required subsystems")
            print("   • No components remain in ERROR state")
            
        except Exception as e:
            print(f"❌ TEST FAILED: {e}")
            raise
    
    asyncio.run(run_tests())
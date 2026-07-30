# Task Routing Bug Fix Requirements

## Problem Statement

Simple coding requests like "Write a Python hello world program" are incorrectly routed through the full AI workforce pipeline (Researcher → Developer → Reviewer → CEO) instead of being classified as simple coding tasks that should go directly to the Developer.

## Current Behavior

When a user submits:
```
"Write a Python hello world program"
```

**Actual Result:**
- Classification: `software_development`  
- Pipeline: 4 tasks (researcher → developer → developer → ceo)
- Output: Long multi-page report with requirements analysis
- Duration: ~215 minutes

## Expected Behavior

When a user submits:
```
"Write a Python hello world program"  
```

**Expected Result:**
- Classification: `simple_coding`
- Pipeline: 1 task (developer only)
- Output: Direct Python code: `print("Hello, World!")`
- Duration: ~60 minutes

## Bug Conditions

The bug occurs when:
1. User submits simple, direct coding requests via the web UI
2. Request contains patterns like "hello world", "simple function", "basic calculator"
3. Request does not contain complexity indicators like "project", "system", "architecture"

**Specific Examples That Should Route to Simple Coding:**
- "Write a Python hello world program"
- "Create a simple function that adds two numbers"
- "Make a basic calculator"
- "Write a simple Python function to validate email"
- "Create a basic class for a Person"

## Root Cause Analysis

Based on investigation:
1. The TaskPlanner has enhanced classification logic with `_is_simple_coding_request()` method
2. Unit tests show the planner correctly classifies these requests as `simple_coding`
3. However, the runtime web API shows incorrect classification as `software_development`
4. This suggests an issue in the classification logic execution or category precedence

## Requirements

### 1. Fix Classification Logic
The TaskPlanner classification must correctly identify simple coding requests and route them to the `simple_coding` category.

### 2. Preserve Complex Routing
Complex projects must continue using the full workforce pipeline:
- "Build a scalable e-commerce platform" → `software_development` (4 tasks)
- "Design and implement a microservices architecture" → `software_development` (4 tasks)

### 3. Preserve Other Categories
All existing category routing must be preserved:
- Website projects → `website` category
- API projects → `api` category  
- UI projects → `ui` category
- Research tasks → `research` category
- Marketing tasks → `marketing` category

### 4. Runtime Consistency
The web application runtime behavior must match the planner unit test behavior exactly.

## Acceptance Criteria

### 1.1 Simple Coding Classification
**Given** a user submits "Write a Python hello world program"
**When** the TaskPlanner classifies the request
**Then** it should return category "simple_coding"

### 1.2 Simple Coding Execution  
**Given** a request is classified as "simple_coding"
**When** the task pipeline executes
**Then** it should create exactly 1 task assigned to "developer"

### 1.3 Simple Coding Output
**Given** a simple coding task completes
**When** the user retrieves the result
**Then** it should contain runnable code without lengthy analysis

### 2.1 Complex Project Classification
**Given** a user submits "Build a scalable e-commerce platform"  
**When** the TaskPlanner classifies the request
**Then** it should return category "software_development"

### 2.2 Complex Project Execution
**Given** a request is classified as "software_development"
**When** the task pipeline executes  
**Then** it should create 4 tasks (researcher → developer → developer → ceo)

### 3.1 Website Category Preservation
**Given** a user submits "Build a landing page for our product"
**When** the TaskPlanner classifies the request
**Then** it should return category "website"

### 3.2 API Category Preservation  
**Given** a user submits "Create a REST API for user management"
**When** the TaskPlanner classifies the request
**Then** it should return category "api"

### 4.1 Runtime Consistency
**Given** the enhanced TaskPlanner logic
**When** tested via web API endpoint /api/v1/task
**Then** results should match unit test classifications exactly

## Success Metrics

1. **Performance Improvement**: Simple requests execute 75% faster (215min → 60min)
2. **Task Reduction**: Simple requests use 75% fewer tasks (4 → 1)
3. **User Experience**: Direct code delivery instead of analysis reports
4. **Compatibility**: Zero regressions in existing functionality

## Testing Requirements

1. **Unit Tests**: Verify planner classification logic
2. **Integration Tests**: Verify end-to-end web API behavior  
3. **Regression Tests**: Verify all existing categories still work
4. **Performance Tests**: Measure execution time improvements
# Implementation Tasks: `topo_planner`

## 1. Package Setup & Data Contracts

- [x] 1.1 Create `src/topo_planner/contracts.py` defining frozen Pydantic v2 models `TaskSpec` (`task_id: str` with length `1..128`, `depends_on: tuple[str, ...]` defaulting to `()` with length `0..128`, `ConfigDict(extra="forbid", frozen=True)`) and `ExecutionPlan` (`ordered_task_ids: tuple[str, ...]`, `layer_count: int` with `ge=1`, `ConfigDict(extra="forbid", frozen=True)`) (REQ-001, REQ-002, REQ-003).
- [x] 1.2 Create `src/topo_planner/__init__.py` re-exporting `ExecutionPlan`, `TaskSpec`, and `compile_execution_plan` in `__all__`.

## 2. Bounded Deterministic Kahn Planner

- [x] 2.1 Create `src/topo_planner/planner.py` defining `MIN_MAX_STEPS = 1`, `MAX_MAX_STEPS = 1_000_000`, `DEFAULT_MAX_STEPS = 10_000`, and internal `_StepBudget` with `consume()` that increments the step counter and raises a descriptive `ValueError` immediately when steps exceed `max_steps` (REQ-010).
- [x] 2.2 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = DEFAULT_MAX_STEPS) -> ExecutionPlan` input validation: reject `bool`, non-`int`, or out-of-range `max_steps` outside `1..1_000_000` with `ValueError`, and reject empty `tasks` with `ValueError` (REQ-004, REQ-005).
- [x] 2.3 Implement task indexing and edge construction in `compile_execution_plan`: detect duplicate `task_id` values, detect self-loops (`dep_id == task.task_id`), detect unknown dependency IDs, deduplicate repeated prerequisite references per task, initialize `in_degree`, `dependents`, and `depth`, and charge every loop iteration to `_StepBudget` (REQ-006, REQ-007, REQ-008, REQ-010, REQ-012).
- [x] 2.4 Implement min-heap (`heapq`) ready-frontier initialization, lexicographically smallest Kahn topological traversal, iterative critical-path depth computation (`layer_count`) without recursion, post-traversal cycle detection reporting blocked task IDs via `ValueError`, and return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)` (REQ-009, REQ-010, REQ-011, REQ-013).

## 3. Unit Testing & Verification

- [x] 3.1 Create `tests/test_topo_planner.py` with `pytest` tests for normal execution and critical-path depth: independent tasks, diamond DAG, multi-frontier lexicographical tie-breaking, duplicate prerequisite deduplication, disconnected acyclic components with differing depths, and a 2,000-node deep linear chain (`max_steps=100_000`) verifying no `RecursionError` and `layer_count == 2000` (REQ-011, REQ-012, REQ-013).
- [x] 3.2 Add `pytest` tests in `tests/test_topo_planner.py` for validation and fault handling: empty `tasks`, duplicate `task_id`, self-loop, unknown dependency ID, multi-node cycles (pure cycle and cycle alongside an acyclic root), invalid `max_steps` (`0`, `-1`, `1_000_001`, `True`, `False`), and step-budget exhaustion (`max_steps=2` on 5 tasks) (REQ-004, REQ-005, REQ-006, REQ-007, REQ-008, REQ-009, REQ-010).
- [x] 3.3 Add `pytest` tests in `tests/test_topo_planner.py` for Pydantic v2 schema enforcement and immutability: `TaskSpec` rejecting empty `task_id`, `len(task_id) == 129`, `len(depends_on) == 129`, extra fields, and mutation; `ExecutionPlan` rejecting `layer_count=0`, extra fields, and mutation (REQ-001, REQ-002, REQ-003).
- [x] 3.4 Run `pytest` to confirm the entire test suite passes cleanly and toggle all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.

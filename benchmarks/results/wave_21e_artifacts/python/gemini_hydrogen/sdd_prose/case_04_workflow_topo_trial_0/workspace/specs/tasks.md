# Tasks: topo_planner

## 1. Package Setup & Data Contracts

- [x] 1.1 Create `src/topo_planner/__init__.py` (if needed for package discovery) and `src/topo_planner/contracts.py` with Python 3.14 type annotations.
- [x] 1.2 Implement `TaskSpec(BaseModel)` in `src/topo_planner/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `task_id: str = Field(min_length=1, max_length=128)`, and `depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)` (REQ-1).
- [x] 1.3 Implement `ExecutionPlan(BaseModel)` in `src/topo_planner/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `ordered_task_ids: tuple[str, ...]`, and `layer_count: int = Field(ge=1)` (REQ-2).

## 2. Planner Implementation

- [x] 2.1 Implement `_StepBudget` in `src/topo_planner/planner.py` to track loop iterations via `tick(count=1)` and raise a descriptive `ValueError` immediately when steps exceed `max_steps` (REQ-12).
- [x] 2.2 Implement input validation in `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` to reject non-integer/boolean or out-of-range `max_steps` (`1..1_000_000`) with `ValueError` (REQ-3) and reject empty `tasks` tuples with `ValueError` (REQ-4).
- [x] 2.3 Implement `_build_graph` in `src/topo_planner/planner.py` to detect duplicate `task_id` entries (REQ-5), reject self-loops (REQ-6), reject unknown dependencies (REQ-7), deduplicate per-task `depends_on` edges while preserving order (REQ-10), and tick `_StepBudget` on every task and edge.
- [x] 2.4 Implement `_topological_sort` in `src/topo_planner/planner.py` using Kahn's algorithm with `heapq` to always pop the lexicographically smallest ready `task_id` (REQ-9), tick `_StepBudget` per pop and edge traversal, and raise a descriptive `ValueError` if `len(ordered) != len(task_ids)` (REQ-8).
- [x] 2.5 Implement `_compute_layer_count` in `src/topo_planner/planner.py` to iteratively compute critical-path node depth over `ordered_task_ids` without recursion, ticking `_StepBudget` per node, and returning `max(depths.values())` (REQ-11).
- [x] 2.6 Wire `_StepBudget`, input validation, `_build_graph`, `_topological_sort`, and `_compute_layer_count` together in `compile_execution_plan` to return `ExecutionPlan`.

## 3. Unit Testing & Verification

- [x] 3.1 Create `tests/test_topo_planner.py` with `pytest` tests for `TaskSpec` and `ExecutionPlan` Pydantic validation (field lengths, `layer_count >= 1`, `extra="forbid"`, immutability) (REQ-1, REQ-2).
- [x] 3.2 Add unit tests for normal DAG execution: reverse-ordered linear chain, diamond DAG lexicographical tie-breaking, disconnected independent tasks (`layer_count == 1`), and duplicate `depends_on` entries within a single `TaskSpec` (REQ-9, REQ-10, REQ-11).
- [x] 3.3 Add scalability unit test for a 2,000-task linear chain verifying iterative execution completes without `RecursionError` and returns `layer_count == 2000` (REQ-11).
- [x] 3.4 Add unit tests for all error paths: empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, 2-node and 3-node cycles, invalid `max_steps` (`0`, `-1`, `1_000_001`, `True`, `False`), and `max_steps` budget exhaustion (e.g., 10-task DAG with `max_steps=3`) (REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-12).
- [x] 3.5 Run `pytest` on `tests/test_topo_planner.py` and verify all tests pass.

# tasks.md
# Implementation Tasks: topo_planner

## 1. Package Setup & Data Contracts

- [x] 1.1 Create `src/topo_planner/contracts.py` defining the frozen Pydantic v2 `TaskSpec` model (`extra="forbid"`, `frozen=True`, `task_id: str` with `min_length=1, max_length=128`, and `depends_on: tuple[str, ...]` with `default=(), max_length=128`) satisfying REQ-01, REQ-02, and REQ-03.
- [x] 1.2 Define the frozen Pydantic v2 `ExecutionPlan` model (`extra="forbid"`, `frozen=True`, `ordered_task_ids: tuple[str, ...]`, and `layer_count: int` with `ge=1`) in `src/topo_planner/contracts.py` satisfying REQ-03.
- [x] 1.3 Create `src/topo_planner/__init__.py` re-exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` in `__all__`.

## 2. Core Planner & Graph Validation

- [x] 2.1 Create `src/topo_planner/planner.py` with the `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` signature and explicit Python 3.14 type annotations.
- [x] 2.2 Implement centralized bounded-execution helper `_increment_step(steps: int, max_steps: int) -> int` raising `ValueError` when `steps > max_steps` (REQ-10).
- [x] 2.3 Implement entry validation in `compile_execution_plan` to reject `max_steps < 1` or `max_steps > 1_000_000` (REQ-04), empty `tasks` tuples (REQ-05), and duplicate `task_id` entries (REQ-06) with `ValueError`.
- [x] 2.4 Implement graph construction and dependency validation: reject self-loops (`dep == task.task_id`, REQ-08) and unknown dependencies (`dep not in task_ids`, REQ-07) with `ValueError`, deduplicate per-task `depends_on` entries via `set[str]` (REQ-12), and build forward adjacency lists (`dependents`) and `in_degree` counts while advancing the step budget.
- [x] 2.5 Implement lexicographical Kahn's topological sort using `heapq` (`heapify`, `heappop`, `heappush`) so ready tasks with `in_degree == 0` are always emitted in lexicographically smallest `task_id` order (REQ-11) within the `max_steps` budget (REQ-10).
- [x] 2.6 Implement iterative critical-path depth calculation in topological order (`1` if `deps` is empty else `1 + max(depths[d] for d in deps)`) without recursion (REQ-13, REQ-14).
- [x] 2.7 Implement cycle detection checking `len(ordered) != len(tasks)` and raising `ValueError` for cycles of length >= 2 (REQ-09), then return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max(depths.values()))`.

## 3. Unit Testing & Verification

- [x] 3.1 Create `tests/test_topo_planner.py` with contract validation tests verifying `ValidationError` for invalid `task_id` lengths (`0`, `129`), `depends_on` exceeding `128` entries, extra unexpected fields on `TaskSpec`/`ExecutionPlan`, and frozen model immutability (REQ-01..03).
- [x] 3.2 Add unit tests for valid planning scenarios: single task (`layer_count == 1`), multiple independent tasks sorted lexicographically (`layer_count == 1`), diamond DAG (`("a", "b", "c", "d")`, `layer_count == 3`), asymmetric multi-branch DAG (`layer_count == 4`), duplicate dependency IDs deduplicated per task, and a deep linear chain (e.g., 2,000 tasks) confirming iterative depth calculation avoids recursion limits (REQ-11..14).
- [x] 3.3 Add unit tests for rejection and bound-enforcement scenarios: empty `tasks`, duplicate `task_id`, unknown dependency ID, self-loop, 2-node and 3-node cycles, out-of-range `max_steps` (`0`, `-1`, `1_000_001`), valid boundary `max_steps` (`1`, `1_000_000`), and a valid graph exceeding a tight `max_steps` budget (REQ-04..10).
- [x] 3.4 Run `pytest` on `tests/test_topo_planner.py` and verify all tests pass with no skipped assertions or errors.

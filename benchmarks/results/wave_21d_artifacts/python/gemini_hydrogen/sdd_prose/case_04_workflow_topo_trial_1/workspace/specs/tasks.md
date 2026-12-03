# tasks.md
# Implementation Tasks: `topo_planner`

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Initialize package and test layout (`src/topo_planner/__init__.py`, `src/topo_planner/contracts.py`, `src/topo_planner/planner.py`, `tests/test_topo_planner.py`).
- [x] 1.2 Implement `TaskSpec` and `ExecutionPlan` in `src/topo_planner/contracts.py` using `pydantic.BaseModel` with `ConfigDict(extra="forbid", frozen=True)` and field constraints (`task_id` length `1..128`, `depends_on` default `()` with `max_length=128`, `layer_count` `ge=1`) (REQ-1, REQ-2, REQ-3).
- [x] 1.3 Configure public package re-exports (`TaskSpec`, `ExecutionPlan`, `compile_execution_plan`) and `__all__` in `src/topo_planner/__init__.py`.

## Phase 2: Topological Planner Implementation

- [x] 2.1 Implement `_validate_inputs` in `src/topo_planner/planner.py` to reject `max_steps` when `isinstance(max_steps, bool)`, `< 1`, or `> 1_000_000`, and reject empty `tasks` tuples with descriptive `ValueError` exceptions (REQ-4, REQ-5).
- [x] 2.2 Implement `_build_graph` in `src/topo_planner/planner.py` to detect duplicate `task_id` values, deterministically deduplicate `depends_on` via `tuple(dict.fromkeys(...))`, reject self-loops and unknown dependencies with `ValueError`, and build `dependents`, `dedup_deps`, and `in_degree` mappings (REQ-6, REQ-7, REQ-8, REQ-11).
- [x] 2.3 Implement `_run_kahn_schedule` in `src/topo_planner/planner.py` using `heapq` for lexicographically smallest ready-task selection, enforcing `steps <= max_steps`, computing critical-path node depths iteratively without recursion, and raising `ValueError` on cycles (`len(ordered) != len(tasks)`) (REQ-9, REQ-10, REQ-12, REQ-13, REQ-14).
- [x] 2.4 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` in `src/topo_planner/planner.py` orchestrating the three phases and returning `ExecutionPlan`.

## Phase 3: Unit Tests & Verification

- [x] 3.1 Add contract validation tests in `tests/test_topo_planner.py` verifying `ValidationError` for empty/overlong `task_id`, `> 128` `depends_on` entries, and unexpected extra fields on `TaskSpec` and `ExecutionPlan` (REQ-1, REQ-2, REQ-3).
- [x] 3.2 Add normal DAG scheduling tests in `tests/test_topo_planner.py` covering single task (`layer_count=1`), disconnected tasks, lexicographical tie-breaking (`a, c, b, d`, `layer_count=3`), diamond DAG (`start, left, right, join`, `layer_count=4`), and duplicate `depends_on` deduplication (`a, b`, `layer_count=2`) (REQ-10, REQ-11, REQ-12, REQ-13).
- [x] 3.3 Add graph integrity and cycle error tests in `tests/test_topo_planner.py` covering empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, 2-node cycle, and 3-node cycle raising `ValueError` (REQ-5, REQ-6, REQ-7, REQ-8, REQ-9).
- [x] 3.4 Add bounded execution and iterative depth tests in `tests/test_topo_planner.py` covering `max_steps=0`, `max_steps=1_000_001`, `max_steps=True`, 5-task DAG with `max_steps=3`, and a 2,000-task linear chain succeeding without `RecursionError` (REQ-4, REQ-13, REQ-14).
- [x] 3.5 Run `pytest tests/test_topo_planner.py` and verify all unit tests pass.

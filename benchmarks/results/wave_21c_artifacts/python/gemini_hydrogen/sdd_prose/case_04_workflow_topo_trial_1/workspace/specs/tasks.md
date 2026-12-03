# tasks.md
# Tasks: `topo_planner`

## 1. Data Contracts & Package Exports

- [x] 1.1 Create `src/topo_planner/contracts.py` defining immutable Pydantic v2 models `TaskSpec` (`task_id`: `str` with `min_length=1, max_length=128`; `depends_on`: `tuple[str, ...]` with `default=(), max_length=128`; `extra="forbid", frozen=True`) and `ExecutionPlan` (`ordered_task_ids`: `tuple[str, ...]`; `layer_count`: `int` with `ge=1`; `extra="forbid", frozen=True`) (REQ-01, REQ-02, REQ-03).
- [x] 1.2 Create `src/topo_planner/__init__.py` exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` in `__all__`.

## 2. Deterministic Bounded Planner Implementation

- [x] 2.1 Create `src/topo_planner/planner.py` with constants `_MIN_MAX_STEPS = 1` and `_MAX_MAX_STEPS = 1_000_000`, and implement `_validate_inputs(tasks, max_steps)` to reject `bool` or non-`int` `max_steps`, enforce `1 <= max_steps <= 1_000_000`, and reject empty `tasks` with descriptive `ValueError` exceptions (REQ-04, REQ-05).
- [x] 2.2 Implement `_consume_step(steps, max_steps)` and `_build_graph(tasks, max_steps)` in `src/topo_planner/planner.py` to register tasks, reject duplicate `task_id` values, deduplicate `task.depends_on` via `dict.fromkeys`, reject self-loops and unknown dependencies with `ValueError`, and enforce `max_steps` bounds on every iteration (REQ-06, REQ-07, REQ-08, REQ-10).
- [x] 2.3 Implement `_run_kahn_with_depth(in_degree, dependents, steps, max_steps)` in `src/topo_planner/planner.py` using `heapq` for lexicographically smallest Kahn ordering, iterative critical-path `depth` tracking without recursion, `max_steps` enforcement, and cycle detection raising `ValueError` when `len(ordered) != len(in_degree)` (REQ-09, REQ-10, REQ-11, REQ-12, REQ-13).
- [x] 2.4 Implement `compile_execution_plan(tasks, *, max_steps=10_000) -> ExecutionPlan` in `src/topo_planner/planner.py` orchestrating `_validate_inputs`, `_build_graph`, and `_run_kahn_with_depth`.

## 3. Unit Testing & Verification

- [x] 3.1 Create `tests/test_topo_planner.py` with contract validation tests for `TaskSpec` and `ExecutionPlan` covering `task_id` length bounds (`0`, `129`), `depends_on` length bound (`129`), `extra="forbid"` rejection, and `frozen=True` immutability (REQ-01, REQ-02, REQ-03).
- [x] 3.2 Add unit tests in `tests/test_topo_planner.py` for all acceptance scenarios: deterministic lexicographical Kahn ordering, diamond DAG with independent task (`layer_count=3`), all independent tasks (`layer_count=1`), empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, 2-node and 3-node cycles, execution exceeding `max_steps`, and invalid `max_steps` bounds (`0`, `-1`, `1_000_001`, `True`, `False`) (REQ-04..REQ-13).
- [x] 3.3 Add edge-case tests in `tests/test_topo_planner.py` for duplicate dependencies within a single `TaskSpec.depends_on`, single-task DAG (`layer_count=1`), and a deep linear chain of 1,500 tasks verifying iterative `layer_count` calculation without `RecursionError` (REQ-12, REQ-13).
- [x] 3.4 Run `pytest` on `tests/test_topo_planner.py` and verify all tests pass with zero failures or skipped assertions.

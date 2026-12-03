# tasks.md
# Tasks: `topo_planner`

## 1. Package Scaffolding & Data Contracts

- [x] 1.1 Create `src/topo_planner/contracts.py` defining immutable, strict Pydantic v2 models `TaskSpec` (`task_id` length `1..128`, `depends_on` tuple length `0..128` defaulting to `()`) and `ExecutionPlan` (`ordered_task_ids`, `layer_count >= 1`) with `ConfigDict(extra="forbid", frozen=True)` (REQ-01, REQ-02).
- [x] 1.2 Create `src/topo_planner/__init__.py` re-exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` in `__all__`.

## 2. Topological Planner Implementation

- [x] 2.1 Implement `MAX_ALLOWED_STEPS = 1_000_000` and `_StepBudget` in `src/topo_planner/planner.py` to track cumulative loop iterations via `tick()` and raise `ValueError` when `max_steps` is exceeded (REQ-11).
- [x] 2.2 Implement `_validate_inputs` in `src/topo_planner/planner.py` to reject non-integer or `bool` `max_steps`, `max_steps` outside `1..1_000_000`, and empty `tasks` tuples with descriptive `ValueError` exceptions (REQ-03, REQ-04).
- [x] 2.3 Implement `_build_graph` in `src/topo_planner/planner.py` to index `task_id`s, reject duplicate `task_id`s, unknown dependencies, and self-loops, deduplicate per-task `depends_on` entries while preserving order, and tick `_StepBudget` on each task and dependency inspection (REQ-05, REQ-06, REQ-07, REQ-09, REQ-11).
- [x] 2.4 Implement `_kahn_sort` in `src/topo_planner/planner.py` using `heapq` to emit the lexicographically smallest topological ordering, tick `_StepBudget` per node/edge step, and raise `ValueError` if a cycle of length >= 2 prevents all tasks from being emitted (REQ-08, REQ-10, REQ-11).
- [x] 2.5 Implement `_compute_layer_count` in `src/topo_planner/planner.py` to compute critical-path node depth iteratively in topological order without recursion while ticking `_StepBudget` (REQ-11, REQ-12).
- [x] 2.6 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` in `src/topo_planner/planner.py` composing `_validate_inputs`, `_build_graph`, `_kahn_sort`, and `_compute_layer_count`.

## 3. Unit Tests & Verification

- [x] 3.1 Create `tests/test_topo_planner.py` with contract validation tests for `TaskSpec` and `ExecutionPlan` covering field length bounds (`task_id` empty/129 chars, `depends_on` 129 items), `extra="forbid"`, and `frozen=True` immutability (REQ-01, REQ-02).
- [x] 3.2 Add tests in `tests/test_topo_planner.py` for valid DAGs (including input order permutations), independent tasks (`layer_count == 1`), and per-task duplicate `depends_on` deduplication (REQ-08, REQ-09, REQ-12).
- [x] 3.3 Add error-handling tests in `tests/test_topo_planner.py` verifying `ValueError` on empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, 2-node and 3-node cycles, invalid `max_steps` (`0`, `-1`, `1_000_001`, `True`, `False`, `1.5`), and tight `max_steps` exhaustion (REQ-03, REQ-04, REQ-05, REQ-06, REQ-07, REQ-10, REQ-11).
- [x] 3.4 Add a deep linear chain test (2,000 tasks with `max_steps=50_000`) in `tests/test_topo_planner.py` verifying iterative `layer_count == 2000` without `RecursionError` (REQ-12).
- [x] 3.5 Run `pytest` on `tests/test_topo_planner.py` and verify all tests pass.

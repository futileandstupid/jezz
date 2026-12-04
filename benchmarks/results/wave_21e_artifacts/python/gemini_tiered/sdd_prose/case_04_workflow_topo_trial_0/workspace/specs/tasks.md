# Tasks: `topo_planner`

## 1. Package Layout & Data Contracts

- [ ] 1.1 Create `src/topo_planner/contracts.py` with Python 3.14 explicit type annotations defining `TaskSpec(BaseModel)` (`task_id: str` with length `1..128`, `depends_on: tuple[str, ...] = ()` with length `0..128`) and `ExecutionPlan(BaseModel)` (`ordered_task_ids: tuple[str, ...]`, `layer_count: int` with `ge=1`), both configured with `ConfigDict(extra="forbid", frozen=True)`.
- [ ] 1.2 Create `src/topo_planner/__init__.py` re-exporting `ExecutionPlan`, `TaskSpec`, and `compile_execution_plan` via `__all__`.

## 2. Core Planner Implementation (`src/topo_planner/planner.py`)

- [ ] 2.1 Implement `_MIN_MAX_STEPS = 1`, `_MAX_MAX_STEPS = 1_000_000`, the single-responsibility `_StepBudget` class with `tick()` raising descriptive `ValueError` on budget overrun, and `_validate_max_steps(max_steps: int) -> None` rejecting booleans, non-integers, and values outside `1..1_000_000`.
- [ ] 2.2 Implement iterative `_build_dag(tasks: tuple[TaskSpec, ...], budget: _StepBudget) -> tuple[dict[str, list[str]], dict[str, int]]` that ticks `budget` on every loop iteration, rejects duplicate `task_id` entries, rejects self-loops and unknown `depends_on` targets with descriptive `ValueError`s, and deduplicates repeated `depends_on` entries per task.
- [ ] 2.3 Implement iterative `_run_kahn_plan(dependents: dict[str, list[str]], in_degree: dict[str, int], budget: _StepBudget) -> ExecutionPlan` using a `heapq` min-heap for unique lexicographically smallest Kahn ordering, incremental critical-path depth DP (`layer_count`), cycle detection (`len(ordered) != len(in_degree)`), and bounded `budget.tick()` accounting without recursion.
- [ ] 2.4 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` enforcing `_validate_max_steps`, rejecting empty `tasks`, and composing `_StepBudget`, `_build_dag`, and `_run_kahn_plan` with zero exception swallowing.

## 3. Unit Testing & Verification (`tests/test_topo_planner.py`)

- [ ] 3.1 Create `tests/test_topo_planner.py` with tests covering core DAG ordering and critical-path depth: single task, independent tasks (`layer_count == 1`), diamond DAG (`("a", "b", "c", "d")`, `layer_count == 3`), lexicographical tie-breaking where a newly unlocked smaller task preempts a larger ready task (`("b", "a", "z")`, `layer_count == 2`), asymmetric DAG (`layer_count == 4`), and duplicate `depends_on` edge deduplication.
- [ ] 3.2 Add tests for input validation and error paths: empty `tasks`, duplicate `task_id`, unknown `depends_on` target, self-loop, multi-node cycles (2-node, 3-node, and cycle with acyclic upstream node), out-of-range and boolean `max_steps`, and exceeding the `max_steps` iteration budget.
- [ ] 3.3 Add tests for deep linear chain scalability (1,500 tasks with `max_steps=20_000` completing iteratively without `RecursionError` and returning `layer_count == 1500`) and Pydantic contract validation (`TaskSpec` and `ExecutionPlan` field bounds, `extra="forbid"`, and `frozen=True`).
- [ ] 3.4 Run `pytest` to verify all unit tests pass and confirm full compliance with REQ-01 through REQ-17.

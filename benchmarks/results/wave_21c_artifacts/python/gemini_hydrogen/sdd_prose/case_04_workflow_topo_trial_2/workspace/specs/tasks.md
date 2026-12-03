# tasks.md
# Implementation Tasks: `topo_planner`

## 1. Package Structure & Data Contracts

- [x] 1.1 Create `src/topo_planner/__init__.py` exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan`.
- [x] 1.2 Implement `TaskSpec(BaseModel)` in `src/topo_planner/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `task_id: str = Field(min_length=1, max_length=128)`, and `depends_on: tuple[str, ...] = Field(default=(), max_length=128)` (REQ-1).
- [x] 1.3 Implement `ExecutionPlan(BaseModel)` in `src/topo_planner/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `ordered_task_ids: tuple[str, ...]`, and `layer_count: int = Field(ge=1)`.

## 2. Planner Validation & Compilation

- [x] 2.1 Define `MIN_MAX_STEPS = 1` and `MAX_MAX_STEPS = 1_000_000` and implement `_validate_inputs(tasks, max_steps)` in `src/topo_planner/planner.py` to raise descriptive `ValueError` for out-of-range `max_steps` or empty `tasks` (REQ-2, REQ-3).
- [x] 2.2 Implement `_build_graph(tasks)` in `src/topo_planner/planner.py` to detect duplicate `task_id` entries, deduplicate per-task `depends_on` while preserving order, reject self-loops, reject unknown dependency IDs, and construct `in_degree`, `dependents`, and `unique_deps` (REQ-4, REQ-5, REQ-6).
- [x] 2.3 Implement bounded lexicographically smallest Kahn's algorithm in `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` using `heapq` and enforcing `steps <= max_steps` (REQ-8, REQ-9).
- [x] 2.4 Compute iterative critical-path depth (`depths[current] = 1 if not deps else 1 + max(depths[d] for d in deps)`) during topological traversal and verify `len(ordered) == len(task_map)` to detect cycles of length >= 2 before returning `ExecutionPlan` (REQ-7, REQ-10).

## 3. Unit Tests (`tests/test_topo_planner.py`)

- [x] 3.1 Add tests for valid DAGs: single dependency-free task (`layer_count == 1`), lexicographically smallest tie-breaking (including input permutation invariance), diamond DAG (`layer_count == 3`), and duplicate `depends_on` entries on a single `TaskSpec`.
- [x] 3.2 Add tests for `TaskSpec` contract validation errors: empty `task_id`, `task_id` > 128 characters, `depends_on` > 128 items, and unexpected extra fields.
- [x] 3.3 Add tests for `compile_execution_plan` `ValueError` cases: empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, and multi-node cycles (2-node and 3-node).
- [x] 3.4 Add tests for `max_steps` lower/upper bound rejection (`0`, `1_000_001`) and mid-traversal abort (`5` tasks with `max_steps=3`).
- [x] 3.5 Add test for a deep linear chain of `2,500` tasks verifying completion without `RecursionError` and `layer_count == 2500`.

## 4. Verification

- [x] 4.1 Run `pytest` on `tests/test_topo_planner.py` and verify all tests pass with full type-annotation compliance for Python 3.14.

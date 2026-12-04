# Tasks: `topo_planner`

## 1. Package Structure & Data Contracts

- [x] 1.1 Initialize package structure with `src/topo_planner/__init__.py` and export public symbols (`TaskSpec`, `ExecutionPlan`, `compile_execution_plan`).
- [x] 1.2 Implement `TaskSpec` in `src/topo_planner/contracts.py` as a frozen Pydantic `BaseModel` with `extra="forbid"`, `task_id: str` (`min_length=1`, `max_length=128`), and `depends_on: tuple[str, ...]` (`default=()`, `max_length=128`) (REQ-1, REQ-2).
- [x] 1.3 Implement `ExecutionPlan` in `src/topo_planner/contracts.py` as a frozen Pydantic `BaseModel` with `extra="forbid"`, `ordered_task_ids: tuple[str, ...]`, and `layer_count: int` (`ge=1`) (REQ-2, REQ-3).

## 2. Planner Validation & Graph Compilation (`src/topo_planner/planner.py`)

- [x] 2.1 Define step-limit constants (`_MIN_STEPS: int = 1`, `_MAX_STEPS_LIMIT: int = 1_000_000`) and implement `_consume_step(steps: int, max_steps: int) -> int` to raise a descriptive `ValueError` when the step budget is exceeded (REQ-12).
- [x] 2.2 Implement `_validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None` to reject `max_steps` outside `1..1_000_000` and empty `tasks` tuples with descriptive `ValueError` exceptions (REQ-4, REQ-5).
- [x] 2.3 Implement `_build_graph(tasks: tuple[TaskSpec, ...], max_steps: int, steps: int)` to register `known_ids`, reject duplicate `task_id` values, deduplicate `depends_on` entries via `dict.fromkeys`, reject self-loops and unknown dependencies with descriptive `ValueError` exceptions, and track step budget (REQ-6, REQ-7, REQ-8, REQ-11, REQ-12).
- [x] 2.4 Implement `_kahn_lexicographical_sort(...)` using `heapq` min-heap to pop the lexicographically smallest ready `task_id`, enforce `_consume_step`, and raise `ValueError` when `len(ordered) != len(in_degree)` due to dependency cycles (REQ-9, REQ-10, REQ-12).
- [x] 2.5 Implement iterative `_compute_critical_path_depth(...)` in topological order without recursion (`1` when `depends_on` is empty, else `1 + max(depth[d] for d in deps)`), enforcing `_consume_step` and returning `max(depth.values())` (REQ-12, REQ-13).
- [x] 2.6 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` orchestrating validation, graph construction, topological sorting, and critical-path depth calculation.

## 3. Unit Tests (`tests/test_topo_planner.py`)

- [x] 3.1 Add contract boundary tests for `TaskSpec` and `ExecutionPlan` covering `frozen=True` immutability, `extra="forbid"`, `task_id` lengths `0`, `1`, `128`, `129`, `depends_on` lengths `0`, `128`, `129`, and `layer_count >= 1` (REQ-1, REQ-2, REQ-3).
- [x] 3.2 Add validation failure tests verifying `ValueError` on empty `tasks`, `max_steps` at `0` and `1_000_001`, duplicate `task_id`, unknown `depends_on`, self-loops, and 2-node/3-node dependency cycles (REQ-4, REQ-5, REQ-6, REQ-7, REQ-8, REQ-9).
- [x] 3.3 Add bounded execution tests verifying `ValueError` when graph compilation exceeds `max_steps` (e.g., 5 tasks with `max_steps=3`) (REQ-12).
- [x] 3.4 Add planning determinism and edge-deduplication tests verifying lexicographically smallest Kahn ordering (`("a", "b", "c", "d")`), duplicate `depends_on` handling, `layer_count == 1` for independent tasks, and `layer_count == 4` on the diamond DAG (REQ-10, REQ-11, REQ-13).
- [x] 3.5 Add a deep linear chain stress test (2,000 sequential tasks) verifying `layer_count == 2000` and completion without `RecursionError` (REQ-13).

## 4. Verification & Completion

- [x] 4.1 Run `pytest` on `tests/test_topo_planner.py` and confirm all unit tests pass.
- [x] 4.2 Verify Python 3.14 type annotations, `ValueError` error-handling compliance, and mark all `tasks.md` items complete.

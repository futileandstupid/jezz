# Tasks: `topo_planner`

## 1. Package Setup & Data Contracts

- [x] 1.1 Create `src/topo_planner/contracts.py` defining immutable Pydantic v2 models `TaskSpec` (`task_id: str` with length `1..128`, `depends_on: tuple[str, ...]` with default `()` and max length `128`, `extra="forbid"`, `frozen=True`) and `ExecutionPlan` (`ordered_task_ids: tuple[str, ...]`, `layer_count: int` with `ge=1`, `extra="forbid"`, `frozen=True`).
- [x] 1.2 Create `src/topo_planner/__init__.py` exporting `ExecutionPlan`, `TaskSpec`, and `compile_execution_plan` via `__all__`.

## 2. Core Planning Engine (`src/topo_planner/planner.py`)

- [x] 2.1 Implement `_validate_inputs` in `src/topo_planner/planner.py` to enforce `1 <= max_steps <= 1_000_000` and non-empty `tasks`, raising descriptive `ValueError` exceptions on violations.
- [x] 2.2 Implement `_build_graph` in `src/topo_planner/planner.py` to detect duplicate `task_id` entries, deduplicate `depends_on` per task, reject self-loops (`dep_id == task.task_id`), reject unknown dependencies, and construct `deps_by_task`, `dependents`, and `in_degree` mappings.
- [x] 2.3 Implement `_run_kahn_sort` in `src/topo_planner/planner.py` using `heapq` min-heap for lexicographically smallest ready-task selection, bounded `steps <= max_steps` tracking, iterative critical-path `depth` / `layer_count` calculation, and post-loop cycle detection (`len(ordered) != len(in_degree)`).
- [x] 2.4 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` in `src/topo_planner/planner.py` composing `_validate_inputs`, `_build_graph`, and `_run_kahn_sort`.

## 3. Unit Tests (`tests/test_topo_planner.py`)

- [x] 3.1 Add contract validation tests in `tests/test_topo_planner.py` covering `TaskSpec` and `ExecutionPlan` immutability (`frozen=True`), `extra="forbid"`, and field length/value constraints.
- [x] 3.2 Add input guardrail tests in `tests/test_topo_planner.py` covering empty `tasks`, out-of-bounds `max_steps` (`0`, `1_000_001`), and valid boundary values (`1`, `1_000_000`).
- [x] 3.3 Add graph integrity tests in `tests/test_topo_planner.py` covering duplicate `task_id`, unknown `depends_on`, self-loop, 2-node cycle, and multi-node cycle.
- [x] 3.4 Add ordering and critical-path depth tests in `tests/test_topo_planner.py` covering single independent task, multiple independent tasks (lexicographical order, `layer_count == 1`), diamond DAG (`("a", "b", "c", "d")`, `layer_count == 3`), and duplicate `depends_on` edge deduplication.
- [x] 3.5 Add bounded and iterative execution tests in `tests/test_topo_planner.py` covering `max_steps` exceeded (`ValueError` on 5-task chain with `max_steps=3`) and deep 1,500-task linear chain completing with `layer_count == 1500` without `RecursionError`.

## 4. Verification

- [x] 4.1 Run `pytest` against `tests/test_topo_planner.py` and confirm all unit tests pass.

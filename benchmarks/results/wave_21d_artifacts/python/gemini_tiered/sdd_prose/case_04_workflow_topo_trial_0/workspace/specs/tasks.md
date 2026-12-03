# Implementation Tasks: `topo_planner`

## 1. Data Contracts & Package Surface

- [x] 1.1 Create `src/topo_planner/contracts.py` defining frozen Pydantic v2 models `TaskSpec` (`task_id: str` with `min_length=1, max_length=128`; `depends_on: tuple[str, ...]` defaulting to `()` with `min_length=0, max_length=128`) and `ExecutionPlan` (`ordered_task_ids: tuple[str, ...]`; `layer_count: int` with `ge=1`), both configured with `ConfigDict(extra="forbid", frozen=True)` (`REQ-001`–`REQ-004`).
- [x] 1.2 Create `src/topo_planner/__init__.py` re-exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` via `__all__`.

## 2. Topological Planner Engine (`src/topo_planner/planner.py`)

- [x] 2.1 Define `MIN_MAX_STEPS = 1`, `MAX_MAX_STEPS = 1_000_000`, and private helpers `_validate_max_steps` (rejecting `bool`, non-`int`, `< 1`, or `> 1_000_000` with `ValueError`) and `_consume_step` (incrementing the iteration counter and raising `ValueError` when exceeding `max_steps`) (`REQ-005`, `REQ-015`).
- [x] 2.2 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` Phase 1 & Phase 2: validate `max_steps`, reject empty `tasks` with `ValueError` (`REQ-006`), register each `task_id` while detecting duplicates with a descriptive `ValueError` (`REQ-007`), and initialize `dependents`, `in_degree`, and `depth` maps under the `max_steps` guard (`REQ-015`).
- [x] 2.3 Implement Phase 3 graph construction: iterate over each task's `depends_on` under the `max_steps` guard (`REQ-015`), rejecting self-loops (`REQ-008`) and unknown dependency IDs (`REQ-009`) with descriptive `ValueError` exceptions, and deduplicating repeated dependency IDs per task so `in_degree` and `dependents` remain exact (`REQ-010`).
- [x] 2.4 Implement Phase 4 iterative Kahn topological sort using a `heapq` min-heap of zero-in-degree `task_id`s, popping the lexicographically smallest ready task at each step (`REQ-011`), computing critical-path `depth` and `layer_count` iteratively using exact integer arithmetic without recursion (`REQ-012`, `REQ-013`), and enforcing `max_steps` on every pop and edge relaxation (`REQ-015`).
- [x] 2.5 Implement Phase 5 cycle detection and plan return: if `len(ordered) != len(tasks)`, raise a descriptive `ValueError` listing unresolved cyclic task IDs (`REQ-014`); otherwise return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)`.

## 3. Unit Tests & Verification (`tests/test_topo_planner.py`)

- [x] 3.1 Add `pytest` tests in `tests/test_topo_planner.py` verifying `TaskSpec` and `ExecutionPlan` contract rules: valid construction, immutability (`frozen=True`), `task_id` length boundaries (`0`, `1`, `128`, `129`), `depends_on` length boundaries (`128`, `129`), `layer_count < 1`, and rejection of extra fields with `ValidationError` (`REQ-001`–`REQ-004`).
- [x] 3.2 Add `pytest` tests for deterministic ordering, critical-path depth, and edge deduplication: single task, independent tasks across varied input orders, diamond DAG tie-breaking (`layer_count == 3`), uneven parallel branches (`layer_count == 4`), and repeated dependency IDs within a single `TaskSpec` (`REQ-010`–`REQ-012`).
- [x] 3.3 Add `pytest` tests for runtime validation and cycle detection: empty `tasks`, duplicate `task_id`, unknown dependency ID, self-loop, 3-node cycle, and partial cycle attached to a valid root (`REQ-006`–`REQ-009`, `REQ-014`).
- [x] 3.4 Add `pytest` tests for bounded iterative execution: invalid `max_steps` values (`0`, `-5`, `1_000_001`, `True`, `False`, `10.5`), step-limit abort on a 10-task chain with `max_steps=5`, and a 2,000-task linear chain with `max_steps=20_000` succeeding iteratively with `layer_count == 2000` (`REQ-005`, `REQ-013`, `REQ-015`).
- [x] 3.5 Run `pytest` against `tests/test_topo_planner.py`, confirm all tests pass, and mark all completed checklist items in `tasks.md` as `- [x]`.
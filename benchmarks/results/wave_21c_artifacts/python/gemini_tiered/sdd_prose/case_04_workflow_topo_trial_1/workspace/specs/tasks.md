# Tasks: `topo_planner` Deterministic Topological Execution Planner

## Phase 1: Package Structure & Data Contracts

- [x] 1.1 Create `src/topo_planner/contracts.py` with `TaskSpec` (`task_id: str` with `min_length=1, max_length=128`; `depends_on: tuple[str, ...]` defaulting to `()` with `max_length=128`) and `ExecutionPlan` (`ordered_task_ids: tuple[str, ...]`, `layer_count: int`), both configured with `ConfigDict(extra="forbid", frozen=True)` (REQ-001, REQ-002, REQ-003, REQ-004, REQ-005).
- [x] 1.2 Create `src/topo_planner/__init__.py` exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` in `__all__`.

## Phase 2: Deterministic Topological Planner Implementation

- [x] 2.1 Create `src/topo_planner/planner.py` defining `MIN_MAX_STEPS = 1`, `MAX_MAX_STEPS = 1_000_000`, `DEFAULT_MAX_STEPS = 10_000`, and `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = DEFAULT_MAX_STEPS) -> ExecutionPlan` with up-front validation rejecting invalid `max_steps` (including `bool`, non-`int`, `< 1`, `> 1_000_000`) and empty `tasks` via descriptive `ValueError` exceptions (REQ-006, REQ-007).
- [x] 2.2 Implement the exact integer bounded step counter (`_consume_step`) and Pass 1 & Pass 2 graph construction in `compile_execution_plan`: index `known_ids`, reject duplicate `task_id`, reject self-loops and unknown dependencies with descriptive `ValueError`, deduplicate repeated `depends_on` entries per task via `seen_deps`, and initialize `in_degree`, `dependents`, and `depth` (REQ-008, REQ-009, REQ-010, REQ-012, REQ-017).
- [x] 2.3 Implement Pass 3 & Pass 4 iterative min-heap (`heapq`) Kahn topological sorting and exact integer critical-path depth relaxation (`depth[dependent_id] = max(depth[dependent_id], current_depth + 1)`), post-loop cycle detection raising descriptive `ValueError` with blocked task IDs, and return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)` (REQ-005, REQ-011, REQ-013, REQ-014, REQ-015, REQ-016, REQ-017).

## Phase 3: Unit Test Suite

- [x] 3.1 Create `tests/test_topo_planner.py` with contract validation tests for `TaskSpec` and `ExecutionPlan`: default `depends_on == ()`, boundary lengths (`task_id` lengths `1` and `128`, `depends_on` lengths `0` and `128`), `ValidationError` on empty/oversized `task_id`, oversized `depends_on`, extra fields, and immutability (`frozen=True`) (REQ-001, REQ-002, REQ-003, REQ-004, REQ-005).
- [x] 3.2 Add ordering, determinism, and critical-path depth tests in `tests/test_topo_planner.py`: single independent task, multiple independent tasks sorted lexicographically, branching DAG lexicographically smallest Kahn ordering, input permutation invariance, diamond DAG unequal branches (`layer_count == 4`), disconnected components, and deduplication of repeated `depends_on` entries within a task (REQ-012, REQ-013, REQ-014, REQ-015).
- [x] 3.3 Add iterative scalability test in `tests/test_topo_planner.py` compiling a `2_000`-task linear dependency chain with `max_steps=100_000`, asserting no `RecursionError`, `len(ordered_task_ids) == 2_000`, and `layer_count == 2_000` (REQ-016).
- [x] 3.4 Add error-handling and bounded-execution tests in `tests/test_topo_planner.py`: empty `tasks`, duplicate `task_id`, unknown `depends_on`, self-loop, 2-node and 3-node cycles, invalid `max_steps` (`0`, `-1`, `1_000_001`, `True`, `False`), and exceeding `max_steps` on a valid DAG (REQ-006, REQ-007, REQ-008, REQ-009, REQ-010, REQ-011, REQ-017).

## Phase 4: Verification & Completion

- [x] 4.1 Run `pytest` on `tests/test_topo_planner.py` and verify all tests pass with zero warnings or errors.
- [x] 4.2 Verify public package exports from `topo_planner`, strict Python 3.14 type annotations, exact integer arithmetic (no `float` usage), and update all checklist items in `tasks.md` from `- [ ]` to `- [x]`.

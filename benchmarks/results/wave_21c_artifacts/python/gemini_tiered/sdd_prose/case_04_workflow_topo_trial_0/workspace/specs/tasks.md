# Tasks: `topo_planner`

## 1. Package Setup & Data Contracts

- [x] 1.1 Create `src/topo_planner/contracts.py` defining immutable Pydantic v2 models `TaskSpec` (`task_id: str` with `min_length=1, max_length=128`; `depends_on: tuple[str, ...] = ()` with `min_length=0, max_length=128`) and `ExecutionPlan` (`ordered_task_ids: tuple[str, ...]`; `layer_count: int` with `ge=1`), both configured with `ConfigDict(extra="forbid", frozen=True)` (REQ-001, REQ-002, REQ-003, REQ-004).
- [x] 1.2 Create `src/topo_planner/__init__.py` re-exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` in `__all__`.

## 2. Planner Engine Implementation (`src/topo_planner/planner.py`)

- [x] 2.1 Define module constants (`MIN_MAX_STEPS = 1`, `MAX_MAX_STEPS = 1_000_000`, `DEFAULT_MAX_STEPS = 10_000`) and the internal `_StepBudget` helper class (`__slots__ = ("_limit", "_used")`, `tick()`) that raises a descriptive `ValueError` whenever loop iterations exceed `max_steps` (REQ-014).
- [x] 2.2 Implement Phase 1 input validation in `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan`: reject `bool`, non-`int`, `< 1`, or `> 1_000_000` for `max_steps`, and reject empty `tasks` (`len(tasks) == 0`) with descriptive `ValueError` exceptions (REQ-005, REQ-006).
- [x] 2.3 Implement Phase 2 node registration and duplicate `task_id` detection, initializing `in_degree`, `dependents`, and `depth` (default `1`) while calling `budget.tick()` on each iteration (REQ-007, REQ-014).
- [x] 2.4 Implement Phase 3 dependency validation and adjacency construction: call `budget.tick()` on task and dependency loops, raise `ValueError` on self-loops (`dep_id == task.task_id`) and unknown dependencies (`dep_id not in in_degree`), and deduplicate repeated dependency entries per task before updating `dependents` and `in_degree` (REQ-008, REQ-009, REQ-010, REQ-014).
- [x] 2.5 Implement Phase 4 min-heap initialization (`heapq.heapify`) collecting all tasks with `in_degree == 0` while calling `budget.tick()` per task (REQ-011, REQ-014).
- [x] 2.6 Implement Phase 5 strictly iterative Kahn's min-heap traversal and critical-path depth relaxation (`depth[dependent_id] = max(depth[dependent_id], depth[current] + 1)`), tracking `max_depth` and calling `budget.tick()` on every outer and inner loop iteration without recursion (REQ-011, REQ-013, REQ-014, REQ-015).
- [x] 2.7 Implement Phase 6 cycle detection (`len(ordered) != len(tasks)` raises descriptive `ValueError`) and return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)` (REQ-012).

## 3. Unit Testing (`tests/test_topo_planner.py`)

- [x] 3.1 Add contract tests for `TaskSpec` and `ExecutionPlan` verifying defaults, immutability (`frozen=True`), `extra="forbid"` rejection, `task_id` length bounds (`0`, `1`, `128`, `129`), `depends_on` length bounds (`0`, `128`, `129`), and `layer_count` bounds (`0` rejected, `1` accepted) (REQ-001..REQ-004).
- [x] 3.2 Add topological ordering and determinism tests covering independent tasks (`layer_count == 1`), diamond DAGs, lexicographical tie-breaking when newly unlocked tasks sort earlier than already-ready tasks, input-order permutation invariance, and duplicate dependency deduplication (REQ-010, REQ-011).
- [x] 3.3 Add critical-path depth tests covering single-layer graphs, balanced diamonds, uneven parallel branches (`root -> short -> sink` vs `root -> mid1 -> mid2 -> sink`), and disconnected multi-component DAGs (REQ-013).
- [x] 3.4 Add graph-integrity error tests asserting descriptive `ValueError` for empty `tasks`, duplicate `task_id`, unknown dependency ID, self-loop, 2-node cycle, and 3-node cycle with an acyclic prefix (REQ-006..REQ-009, REQ-012).
- [x] 3.5 Add step-budget and non-recursive execution tests verifying `ValueError` for invalid `max_steps` (`0`, `-1`, `1_000_001`, `True`, `False`, `10.5`), mid-execution abort when `max_steps` is exceeded on a 20-task DAG, and successful iterative compilation of a 2,000-node linear chain (`layer_count == 2000`, no `RecursionError`) (REQ-005, REQ-014, REQ-015).

## 4. Verification & Finalization

- [x] 4.1 Run `pytest` on `tests/test_topo_planner.py` and confirm all unit tests pass cleanly.
- [x] 4.2 Verify public imports (`from topo_planner import TaskSpec, ExecutionPlan, compile_execution_plan`), Python 3.14 type annotations, and exact adherence to `spec.md` and `design.md`.

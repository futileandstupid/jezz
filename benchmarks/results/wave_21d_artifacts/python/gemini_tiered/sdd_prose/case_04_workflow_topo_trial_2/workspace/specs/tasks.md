# Implementation Tasks: `topo_planner`

## Phase 1: Package Scaffolding & Data Contracts

- [x] 1.1 Create `src/topo_planner/contracts.py` implementing immutable Pydantic v2 models `TaskSpec` (`task_id: str` with `min_length=1, max_length=128`; `depends_on: tuple[str, ...]` with `default=(), min_length=0, max_length=128`) and `ExecutionPlan` (`ordered_task_ids: tuple[str, ...]`; `layer_count: int` with `ge=1`), both configured with `ConfigDict(extra="forbid", frozen=True)` (REQ-001 to REQ-005).
- [x] 1.2 Create `src/topo_planner/__init__.py` re-exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` via `__all__`.

## Phase 2: Bounded Topological Planner (`src/topo_planner/planner.py`)

- [x] 2.1 Define `MIN_MAX_STEPS: int = 1`, `MAX_MAX_STEPS: int = 1_000_000`, and the single-responsibility `_StepBudget` helper class (`__slots__ = ("_limit", "_count")`, `tick() -> None`) in `src/topo_planner/planner.py` to raise a descriptive `ValueError` immediately when iteration count exceeds `max_steps` (REQ-016).
- [x] 2.2 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` parameter and input validation: reject `bool`, non-`int`, `< MIN_MAX_STEPS`, or `> MAX_MAX_STEPS` for `max_steps` (REQ-006), reject empty `tasks` (REQ-007), and index `tasks` while rejecting duplicate `task_id` entries with descriptive `ValueError`s and ticking `_StepBudget` (REQ-008).
- [x] 2.3 Implement graph construction in `compile_execution_plan`: iterate over each task's `depends_on` with `_StepBudget.tick()`, reject self-loops (`dep_id == task.task_id`, REQ-010) and unknown dependencies (`dep_id not in task_by_id`, REQ-009), deduplicate repeated dependencies per task via `seen_deps` (REQ-012), and populate `dependents`, `in_degree`, and initial `depth` (`1` for all tasks).
- [x] 2.4 Implement iterative lexicographically smallest Kahn topological sort using `heapq` (`heapify`, `heappop`, `heappush`) and iterative critical-path depth relaxation (`depth[dependent_id] = max(depth[dependent_id], depth[current] + 1)`, tracking `max_depth`), invoking `_StepBudget.tick()` on every ready-heap initialization item, heap pop, and edge relaxation without recursion (REQ-013, REQ-014, REQ-015, REQ-016).
- [x] 2.5 Implement post-traversal cycle detection checking `len(ordered) != len(tasks)` and raising a descriptive `ValueError` listing remaining blocked task IDs in sorted order (REQ-011), then return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

## Phase 3: Unit & Acceptance Tests (`tests/test_topo_planner.py`)

- [x] 3.1 Write `pytest` tests in `tests/test_topo_planner.py` verifying `TaskSpec` and `ExecutionPlan` contract validation: valid boundary lengths (`len(task_id)` of `1` and `128`; `len(depends_on)` of `0` and `128`), rejection of `task_id=""`, `task_id="x" * 129`, `len(depends_on) == 129`, `layer_count < 1`, unexpected extra fields (`extra="forbid"`), and immutability (`frozen=True`) (REQ-001 to REQ-005).
- [x] 3.2 Write `pytest` tests in `tests/test_topo_planner.py` verifying scheduling and critical-path depth: independent tasks (`layer_count == 1`), diamond DAG, asymmetric branch global lexicographical tie-breaking (`("b", "z", "a")`, `layer_count == 2`), multi-path DAG with shortcut edge (`layer_count == 4`), duplicate dependency deduplication within a single `TaskSpec`, and input permutation invariance (REQ-012 to REQ-015).
- [x] 3.3 Write `pytest` tests in `tests/test_topo_planner.py` verifying defensive `ValueError` handling: empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, multi-node cycle (including cycle alongside an acyclic task), invalid `max_steps` (`0`, `-5`, `1_000_001`, `True`, `False`, `1.5`, `"10"`), and step budget exhaustion (10-task chain with `max_steps=3`) (REQ-006 to REQ-011, REQ-016).
- [x] 3.4 Write `pytest` scalability test in `tests/test_topo_planner.py` verifying a 2,500-task linear chain with `max_steps=100_000` executes iteratively without `RecursionError` and returns `layer_count == 2500` (REQ-015, REQ-016).

## Phase 4: Verification & Completion

- [x] 4.1 Run `pytest` on `tests/test_topo_planner.py`, confirm all tests pass and public imports from `topo_planner` match `spec.md`, and mark all completed checklist items in `tasks.md` as `- [x]`.

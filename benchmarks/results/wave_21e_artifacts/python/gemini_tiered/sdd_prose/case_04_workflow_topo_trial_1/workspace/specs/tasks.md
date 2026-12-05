# Tasks: `topo_planner` Deterministic Topological Execution Planner

## Phase 1: Package Scaffolding & Data Contracts

- [x] 1.1 Create the `src/topo_planner/` package directory and `src/topo_planner/__init__.py` re-exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan`.
- [x] 1.2 Implement `TaskSpec(BaseModel)` in `src/topo_planner/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)`, `task_id: str = Field(min_length=1, max_length=128)`, and `depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)` (REQ-001, REQ-002, REQ-004).
- [x] 1.3 Implement `ExecutionPlan(BaseModel)` in `src/topo_planner/contracts.py` with `model_config = ConfigDict(extra="forbid", frozen=True)`, `ordered_task_ids: tuple[str, ...]`, and `layer_count: int = Field(ge=1)` (REQ-003, REQ-004).

## Phase 2: Input Validation, Bounded Step Counter & Graph Construction

- [x] 2.1 Define module-level step-limit constants (`_MIN_MAX_STEPS: int = 1`, `_MAX_MAX_STEPS: int = 1_000_000`) and implement `_validate_max_steps(max_steps: int) -> int` in `src/topo_planner/planner.py`, rejecting `bool`, non-`int`, values `< 1`, and values `> 1_000_000` with a descriptive `ValueError` (REQ-005).
- [x] 2.2 Implement the cohesive `_StepCounter` helper (`limit: int`, `count: int = 0`, `tick() -> None`) in `src/topo_planner/planner.py` to enforce `max_steps` across all loops and immediately raise a descriptive `ValueError` when `count > limit` (REQ-014).
- [x] 2.3 Implement `_build_dependency_graph(tasks: tuple[TaskSpec, ...], budget: _StepCounter) -> tuple[dict[str, list[str]], dict[str, int]]` in `src/topo_planner/planner.py` to:
  - Register nodes while ticking `budget` and raising a descriptive `ValueError` on duplicate `task_id` (REQ-007).
  - Validate edges while ticking `budget`, raising a descriptive `ValueError` on self-loops (`dep_id == task.task_id`) (REQ-008) and unknown dependencies (`dep_id not in in_degree`) (REQ-009).
  - Deduplicate repeated dependency IDs within a single `TaskSpec.depends_on` so `in_degree` and adjacency lists remain exact (REQ-011).

## Phase 3: Iterative Kahn Traversal, Critical-Path Depth & Public API

- [x] 3.1 Implement `_run_lexicographical_kahn(dependents: dict[str, list[str]], in_degree: dict[str, int], total_tasks: int, budget: _StepCounter) -> tuple[tuple[str, ...], int]` in `src/topo_planner/planner.py` using `heapq` (min-heap) to emit the unique lexicographically smallest topological ordering without recursion (REQ-012, REQ-015).
- [x] 3.2 Compute critical-path node depth (`layer_count`) iteratively during Kahn traversal by initializing `depth[task_id] = 1`, relaxing `depth[dependent] = max(depth[dependent], depth[current] + 1)` on each edge, and tracking `max_depth` with exact integer arithmetic (REQ-013).
- [x] 3.3 Detect directed cycles of length `>= 2` when `len(ordered) != total_tasks` and raise a descriptive `ValueError` identifying the remaining blocked task IDs (REQ-010).
- [x] 3.4 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` in `src/topo_planner/planner.py`, validating `max_steps` and non-empty `tasks` (REQ-005, REQ-006), invoking graph construction and Kahn traversal with `_StepCounter`, and returning `ExecutionPlan`.

## Phase 4: Unit & Edge-Case Testing (`tests/test_topo_planner.py`)

- [x] 4.1 Add contract validation tests in `tests/test_topo_planner.py` covering valid `TaskSpec`/`ExecutionPlan` creation, boundary lengths (`1` and `128`), `frozen=True` immutability, empty/oversized `task_id`, oversized `depends_on`, `layer_count < 1`, and rejection of unexpected fields (`ValidationError`) (REQ-001 to REQ-004).
- [x] 4.2 Add deterministic ordering and critical-path depth tests covering single task, independent tasks (`charlie`, `alpha`, `bravo`), diamond DAG, lexicographical tie-breaking where popping `m` unlocks `a` before `z`, asymmetric branch depths, and duplicate dependency deduplication (`depends_on=("a", "a")`) (REQ-011, REQ-012, REQ-013).
- [x] 4.3 Add graph integrity error-handling tests covering empty `tasks=()`, duplicate `task_id`, unknown dependency ID, self-loop, 2-node cycle, 3-node cycle, and disconnected graphs containing a cycle alongside an acyclic component (REQ-006 to REQ-010).
- [x] 4.4 Add bounded-execution and scalability tests covering invalid `max_steps` (`0`, `-5`, `1_000_001`, `True`, `False`), step budget exhaustion (e.g., 5 tasks with `max_steps=2`), and a 2,000-node linear chain (`max_steps=100_000`) verifying `layer_count == 2000` with no `RecursionError` (REQ-005, REQ-013, REQ-014, REQ-015).

## Phase 5: Verification & Governance Check

- [x] 5.1 Run `pytest` on `tests/test_topo_planner.py` and verify all tests pass with zero warnings or errors.
- [x] 5.2 Audit `src/topo_planner/contracts.py` and `src/topo_planner/planner.py` for Python 3.14 type annotations, exact public signatures, integer-only arithmetic, absence of recursion and silent `except Exception: pass` blocks, and toggle all completed items in `tasks.md` to `- [x]`.

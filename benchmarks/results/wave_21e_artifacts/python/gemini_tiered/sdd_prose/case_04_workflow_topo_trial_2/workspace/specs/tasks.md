# Implementation & Verification Tasks: `topo_planner`

## 1. Data Contracts (`src/topo_planner/contracts.py`)

- [ ] 1.1 Create `src/topo_planner/contracts.py` targeting Python 3.14 with explicit type annotations and Pydantic v2 imports (`BaseModel`, `ConfigDict`, `Field`).
- [ ] 1.2 Implement immutable `TaskSpec(BaseModel)` with `model_config = ConfigDict(extra="forbid", frozen=True)`, `task_id: str = Field(min_length=1, max_length=128)`, and `depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)` (REQ-001, REQ-003).
- [ ] 1.3 Implement immutable `ExecutionPlan(BaseModel)` with `model_config = ConfigDict(extra="forbid", frozen=True)`, `ordered_task_ids: tuple[str, ...]`, and `layer_count: int = Field(ge=1)` (REQ-002, REQ-003).

## 2. Core Planner Implementation (`src/topo_planner/planner.py`)

- [ ] 2.1 Create `src/topo_planner/planner.py` defining `MIN_MAX_STEPS = 1`, `MAX_MAX_STEPS = 1_000_000`, `DEFAULT_MAX_STEPS = 10_000`, and the single-responsibility `_StepBudget` helper class that increments and raises `ValueError` immediately when `_steps > _limit` (REQ-014).
- [ ] 2.2 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = DEFAULT_MAX_STEPS) -> ExecutionPlan` Phase 1 precondition checks: reject `bool`, non-`int`, or out-of-range `max_steps` (`< 1` or `> 1_000_000`) with `ValueError`, and reject empty `tasks` with `ValueError` (REQ-004, REQ-005).
- [ ] 2.3 Implement Phase 2 node registration and duplicate `task_id` detection with `budget.tick()` per task, initializing `task_by_id`, `dependents`, `in_degree`, and `depth` (default `1`) and raising `ValueError` on duplicate `task_id` (REQ-006, REQ-014).
- [ ] 2.4 Implement Phase 3 edge construction with `budget.tick()` per dependency entry, rejecting self-loops (`dep_id == task.task_id`) and unknown `depends_on` IDs with descriptive `ValueError` exceptions, and deduplicating repeated dependency IDs within a single task using `seen_deps` (REQ-007, REQ-008, REQ-010, REQ-014).
- [ ] 2.5 Implement Phase 4 ready-queue seeding (`in_degree == 0`) with `budget.tick()` and `heapq.heapify(ready_heap)` to prepare the min-heap priority queue (REQ-011, REQ-014).
- [ ] 2.6 Implement Phase 5 iterative lexicographical Kahn's topological sort using `heapq.heappop`/`heapq.heappush` and iterative critical-path depth relaxation (`depth[dependent_id] = max(depth[dependent_id], depth[current_id] + 1)`, tracking `max_depth`) with `budget.tick()` on every loop iteration and zero recursion (REQ-011, REQ-012, REQ-013, REQ-014, REQ-015).
- [ ] 2.7 Implement Phase 6 cycle verification (`len(ordered) != len(task_by_id)` raises `ValueError` listing blocked tasks) and return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)` (REQ-009).

## 3. Public Package Facade (`src/topo_planner/__init__.py`)

- [ ] 3.1 Create `src/topo_planner/__init__.py` re-exporting `ExecutionPlan`, `TaskSpec`, and `compile_execution_plan` and defining `__all__`.

## 4. Unit Testing (`tests/test_topo_planner.py`)

- [ ] 4.1 Add `pytest` tests for happy-path ordering and critical-path depth: independent tasks (`layer_count == 1`), linear dependency chains (`layer_count == 3`), lexicographical tie-breaking across newly unlocked ready tasks (`("b", "a", "c", "d")`, `layer_count == 2`), asymmetric diamond DAG (`layer_count == 4`), and deduplicated repeated `depends_on` entries.
- [ ] 4.2 Add `pytest` tests for input and graph validation failures: empty `tasks`, duplicate `task_id`, unknown `depends_on` ID, self-loop, full-graph dependency cycle, and partial-graph cycle alongside an acyclic root.
- [ ] 4.3 Add `pytest` tests for bounded execution and scalability: out-of-range `max_steps` (`0`, `-5`, `1_000_001`) and `bool` values (`True`, `False`), iteration budget exceeded (`max_steps=3` on 5 tasks), and a 1,500-task deep linear chain (`max_steps=50_000`) completing iteratively with `layer_count == 1500`.
- [ ] 4.4 Add `pytest` tests for Pydantic contract enforcement: `TaskSpec` rejecting empty `task_id`, 129-char `task_id`, 129 `depends_on` entries, and extra fields; `ExecutionPlan` rejecting `layer_count=0` and extra fields; and `frozen=True` immutability checks.

## 5. Verification & Completion

- [ ] 5.1 Run `pytest` across `tests/test_topo_planner.py` and verify all tests pass with zero errors or warnings.
- [ ] 5.2 Confirm all public paths, signatures, and requirements in `spec.md` and `design.md` are satisfied, and mark all completed checklist items in `tasks.md` as `- [x]`.

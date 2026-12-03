# tasks.md
# Tasks: topo_planner

## Phase 1: Package & Data Contracts (`src/topo_planner/contracts.py`)

- [x] 1.1 Create package layout (`src/topo_planner/__init__.py`, `src/topo_planner/contracts.py`, `src/topo_planner/planner.py`, `tests/test_topo_planner.py`).
- [x] 1.2 Implement `TaskSpec(BaseModel)` in `src/topo_planner/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `task_id: str = Field(min_length=1, max_length=128)`, and `depends_on: tuple[str, ...] = Field(default=(), max_length=128)` (REQ-1).
- [x] 1.3 Implement `ExecutionPlan(BaseModel)` in `src/topo_planner/contracts.py` with `ConfigDict(extra="forbid", frozen=True)`, `ordered_task_ids: tuple[str, ...]`, and `layer_count: int = Field(ge=1)` (REQ-2).

## Phase 2: Bounded Graph Validation & Topological Planner (`src/topo_planner/planner.py`)

- [x] 2.1 Implement `_consume_step(steps: int, max_steps: int, phase: str) -> int` in `src/topo_planner/planner.py` to enforce the `max_steps` loop-iteration budget and raise a descriptive `ValueError` when exceeded (REQ-9).
- [x] 2.2 Implement `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan` entry-point validation rejecting empty `tasks` (`len(tasks) == 0`) and out-of-range `max_steps` (`< 1` or `> 1_000_000`) with `ValueError` (REQ-3, REQ-4).
- [x] 2.3 Implement bounded task indexing with duplicate `task_id` rejection (`ValueError`) and per-task `depends_on` deduplication (`dict.fromkeys`) (REQ-5).
- [x] 2.4 Implement bounded adjacency (`dependents`) and `in_degree` construction, raising `ValueError` on self-loops (`dep_id == task_id`) and unknown `depends_on` references (REQ-6, REQ-7).
- [x] 2.5 Implement bounded lexicographically smallest Kahn topological sort using `heapq` (`heapify`, `heappop`, `heappush`) and cycle detection raising `ValueError` with sorted blocked `task_id`s when `len(ordered) != len(deps_by_task)` (REQ-8, REQ-10).
- [x] 2.6 Implement iterative single-pass critical-path depth calculation (`layer_count`) in topological order without recursion, returning `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)` (REQ-11, REQ-12).

## Phase 3: Unit Tests & Verification (`tests/test_topo_planner.py`)

- [x] 3.1 Add `pytest` tests for `TaskSpec` and `ExecutionPlan` validating field length/range bounds, `frozen=True` immutability, and `extra="forbid"` (`pydantic.ValidationError`) (REQ-1, REQ-2).
- [x] 3.2 Add `pytest` happy-path tests covering multi-layer DAG lexicographical Kahn ordering, independent tasks (`layer_count == 1`), and duplicate `depends_on` entries on a single `TaskSpec` (REQ-10, REQ-11, REQ-12).
- [x] 3.3 Add `pytest` deep-chain test for a 2,500-task linear dependency chain within `max_steps = 10_000` verifying iterative execution without `RecursionError` and `layer_count == 2500` (REQ-12).
- [x] 3.4 Add `pytest` failure-path tests verifying descriptive `ValueError` for empty `tasks`, `max_steps` bounds (`0`, `1_000_001`), duplicate `task_id`, unknown `depends_on`, self-loop, multi-node cycles, and `max_steps` exhaustion (REQ-3 through REQ-9).
- [x] 3.5 Run `pytest` on `tests/test_topo_planner.py` and confirm all test cases pass.
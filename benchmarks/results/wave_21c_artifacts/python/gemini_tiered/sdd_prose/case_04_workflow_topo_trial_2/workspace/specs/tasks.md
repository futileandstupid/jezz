# Tasks: `topo_planner`

## Phase 1: Data Contracts & Package Exports

- [x] 1.1 Create `src/topo_planner/contracts.py` defining immutable Pydantic v2 models `TaskSpec` (`ConfigDict(extra="forbid", frozen=True)`, `task_id: str = Field(min_length=1, max_length=128)`, `depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)`) and `ExecutionPlan` (`ConfigDict(extra="forbid", frozen=True)`, `ordered_task_ids: tuple[str, ...]`, `layer_count: int = Field(ge=1)`) (`REQ-01`, `REQ-02`, `REQ-03`).
- [x] 1.2 Create `src/topo_planner/__init__.py` re-exporting `ExecutionPlan`, `TaskSpec`, and `compile_execution_plan` via `__all__`.

## Phase 2: Bounded Iterative Topological Planner

- [x] 2.1 Create `src/topo_planner/planner.py` with `MIN_MAX_STEPS: int = 1`, `MAX_MAX_STEPS: int = 1_000_000`, the private `_consume_step(steps: int, max_steps: int) -> int` guard helper, and the exact public signature `compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan`.
- [x] 2.2 Implement Phase 0 validation in `compile_execution_plan`: reject booleans, non-integers, and out-of-range `max_steps` (`< 1` or `> 1_000_000`) with a descriptive `ValueError` (`REQ-04`), and reject empty `tasks` (`len(tasks) == 0`) with a descriptive `ValueError` (`REQ-05`).
- [x] 2.3 Implement Phase 1 iterative task indexing in `compile_execution_plan`: consume a step per task (`REQ-14`), detect duplicate `task_id` entries and raise a descriptive `ValueError` (`REQ-06`), and initialize `known_tasks`, `dependents`, `in_degree`, and `depths` (initialized to `1`).
- [x] 2.4 Implement Phase 2 iterative dependency validation and adjacency construction in `compile_execution_plan`: consume a step per task and dependency (`REQ-14`), reject self-loops (`REQ-07`) and unknown dependency IDs (`REQ-08`) with descriptive `ValueError` exceptions, deduplicate repeated dependency IDs per task (`REQ-09`), and populate `dependents` and `in_degree`.
- [x] 2.5 Implement Phases 3–5 iteratively with zero recursion (`REQ-15`): build the zero in-degree min-heap (`heapq.heapify`), pop the lexicographically smallest ready `task_id` (`REQ-10`), propagate critical-path depth iteratively (`REQ-11`, `REQ-12`) while enforcing `max_steps` on every loop iteration (`REQ-14`), detect cycles when `len(ordered) != len(tasks)` and raise a descriptive `ValueError` listing blocked tasks (`REQ-13`), and return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

## Phase 3: Unit Testing & Verification

- [x] 3.1 Create `tests/test_topo_planner.py` with Pydantic contract tests covering `TaskSpec` default `depends_on == ()`, immutability (`frozen=True`), `task_id` length bounds (`""`, `"x" * 129`), `depends_on` max length (`("a",) * 129`), `ExecutionPlan.layer_count >= 1`, and `extra="forbid"` rejection via `ValidationError` (`REQ-01`, `REQ-02`, `REQ-03`).
- [x] 3.2 Add unit tests in `tests/test_topo_planner.py` verifying deterministic lexicographically smallest Kahn ordering on independent tasks and dependency tie-breaking graphs, input-order invariance, critical-path `layer_count` on uneven diamond DAGs, and duplicate dependency deduplication (`REQ-09`, `REQ-10`, `REQ-11`, `REQ-12`).
- [x] 3.3 Add fault-handling unit tests in `tests/test_topo_planner.py` verifying descriptive `ValueError` exceptions for empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, multi-node cycles (including cycles with acyclic prefixes), and invalid `max_steps` (`0`, `-5`, `1_000_001`, `True`, `False`) (`REQ-04`, `REQ-05`, `REQ-06`, `REQ-07`, `REQ-08`, `REQ-13`).
- [x] 3.4 Add bounded and iterative execution unit tests in `tests/test_topo_planner.py` verifying `max_steps` abort on a 10-task chain with `max_steps=5` and recursion-free execution on a 2,000-task linear chain with `max_steps=20_000` returning `layer_count == 2_000` (`REQ-14`, `REQ-15`).
- [x] 3.5 Execute `pytest` on `tests/test_topo_planner.py` to confirm all tests pass, and update all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.

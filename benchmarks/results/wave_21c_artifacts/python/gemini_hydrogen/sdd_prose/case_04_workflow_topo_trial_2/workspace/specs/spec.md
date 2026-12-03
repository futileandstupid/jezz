# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a deterministic directed acyclic graph (DAG) execution planner targeting Python 3.14 and Pydantic v2. Given a tuple of `TaskSpec` definitions, it validates graph integrity, enforces bounded execution, and compiles an `ExecutionPlan` containing the unique lexicographically smallest Kahn topological order and the critical-path node depth (`layer_count`).

## 2. Package Layout & Public API Signatures

- `src/topo_planner/contracts.py`
  - `class TaskSpec(BaseModel)`
    - `task_id: str` — length `1..128` (`min_length=1, max_length=128`)
    - `depends_on: tuple[str, ...] = ()` — length `0..128` (`max_length=128`)
  - `class ExecutionPlan(BaseModel)`
    - `ordered_task_ids: tuple[str, ...]`
    - `layer_count: int`
- `src/topo_planner/planner.py`
  - `def compile_execution_plan(tasks: tuple[TaskSpec, ...], *, max_steps: int = 10_000) -> ExecutionPlan`
- `tests/test_topo_planner.py`
  - `pytest` unit test suite covering normal flows, determinism, layer depth calculation, validation errors, cycles, and bounded-step enforcement.

## 3. Persona User Stories

### US-1: Deterministic Task Ordering
As a build and workflow orchestrator, I want `compile_execution_plan` to emit the unique lexicographically smallest Kahn topological order for any valid DAG of `TaskSpec` items, so that execution order is 100% reproducible across runs and environments.

### US-2: Critical-Path Depth Calculation
As a pipeline scheduler, I want `ExecutionPlan.layer_count` to report the exact critical-path node depth (`1` for dependency-free graphs, otherwise `max_t(1 + max_{d in deps(t)} depth(d))`) without unbounded recursion, so that I know the minimum number of parallel stages required without risking stack overflow on deep graphs.

### US-3: Strict Contract & Graph Validation
As a platform engineer, I want invalid `TaskSpec` payloads, unknown dependencies, duplicate task IDs, self-loops, cycles, and out-of-range `max_steps` values to raise descriptive `ValueError` exceptions, so that malformed plans fail fast before execution.

### US-4: Bounded Execution Safety
As a reliability engineer, I want graph compilation to enforce an explicit `max_steps` iteration budget (`1..1_000_000`), so that pathological or oversized inputs cannot cause unbounded CPU loops.

## 4. EARS Requirements

- **REQ-1 (Contract Validation):** WHEN a `TaskSpec` is instantiated with a `task_id` shorter than 1 character or longer than 128 characters, OR with `depends_on` containing more than 128 entries, OR with unexpected extra fields, THE SYSTEM SHALL reject the input with a validation error.
- **REQ-2 (Empty Task List):** WHEN `compile_execution_plan` is called with an empty `tasks` tuple, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-3 (`max_steps` Bounds):** WHEN `compile_execution_plan` is called with `max_steps < 1` or `max_steps > 1_000_000`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-4 (Duplicate Task IDs):** WHEN `tasks` contains two or more `TaskSpec` entries with the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-5 (Unknown Dependencies):** WHEN any `TaskSpec.depends_on` references a `task_id` not present in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-6 (Self-Loops):** WHEN any `TaskSpec` lists its own `task_id` in `depends_on`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-7 (Cycle Detection):** WHEN the dependency graph contains a cycle of length >= 2, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-8 (Bounded Step Enforcement):** WHEN the compilation loop iterations exceed `max_steps`, THE SYSTEM SHALL abort traversal and raise a descriptive `ValueError`.
- **REQ-9 (Lexicographically Smallest Kahn Order):** WHEN the input graph is a valid DAG within `max_steps`, THE SYSTEM SHALL emit `ordered_task_ids` by repeatedly selecting and popping the lexicographically smallest ready `task_id` (in-degree 0) using Kahn's algorithm.
- **REQ-10 (Critical-Path `layer_count`):** WHEN the input graph is a valid DAG, THE SYSTEM SHALL compute `layer_count` iteratively in topological order as `1` when no dependencies exist, and `max_t(1 + max_{d in deps(t)} depth(d))` otherwise, without unbounded recursion.

## 5. Acceptance Scenarios

#### Scenario: Single dependency-free task
GIVEN a `tasks` tuple containing one `TaskSpec(task_id="build")`
WHEN `compile_execution_plan(tasks)` is called
THEN it returns `ExecutionPlan(ordered_task_ids=("build",), layer_count=1)`.

#### Scenario: Lexicographically smallest tie-breaking in Kahn's algorithm
GIVEN tasks `"z"` (no deps), `"a"` (no deps), `"m"` (depends on `"z"`), and `"b"` (depends on `"a"`)
WHEN `compile_execution_plan(tasks)` is called
THEN `ordered_task_ids` is `("a", "b", "m", "z")`? Wait: ready initially are `"a"`, `"z"`; pop `"a"` (unlocks `"b"`), ready are `"b"`, `"z"`; pop `"b"`; ready is `"z"`; pop `"z"` (unlocks `"m"`); pop `"m"` -> `("a", "b", "z", "m")` and `layer_count` is `2`.

#### Scenario: Diamond DAG critical-path depth
GIVEN tasks `"a"` (no deps), `"b"` (depends on `"a"`), `"c"` (depends on `"a"`), and `"d"` (depends on `"b"`, `"c"`)
WHEN `compile_execution_plan(tasks)` is called
THEN `ordered_task_ids` is `("a", "b", "c", "d")` and `layer_count` is `3`.

#### Scenario: Reject empty tasks
GIVEN `tasks = ()`
WHEN `compile_execution_plan(tasks)` is called
THEN a `ValueError` is raised.

#### Scenario: Reject duplicate task IDs
GIVEN two `TaskSpec` objects both with `task_id="dup"`
WHEN `compile_execution_plan(tasks)` is called
THEN a `ValueError` is raised.

#### Scenario: Reject unknown dependency ID
GIVEN `TaskSpec(task_id="a", depends_on=("missing",))`
WHEN `compile_execution_plan(tasks)` is called
THEN a `ValueError` is raised.

#### Scenario: Reject self-loop
GIVEN `TaskSpec(task_id="a", depends_on=("a",))`
WHEN `compile_execution_plan(tasks)` is called
THEN a `ValueError` is raised.

#### Scenario: Reject multi-node cycle
GIVEN `TaskSpec(task_id="a", depends_on=("b",))` and `TaskSpec(task_id="b", depends_on=("a",))`
WHEN `compile_execution_plan(tasks)` is called
THEN a `ValueError` is raised.

#### Scenario: Reject invalid `max_steps` bounds
GIVEN valid `tasks` and `max_steps=0` or `max_steps=1_000_001`
WHEN `compile_execution_plan(tasks, max_steps=max_steps)` is called
THEN a `ValueError` is raised.

#### Scenario: Abort when exceeding `max_steps`
GIVEN a valid DAG of 5 tasks and `max_steps=3`
WHEN `compile_execution_plan(tasks, max_steps=3)` is called
THEN a `ValueError` is raised indicating `max_steps` was exceeded.

#### Scenario: Deep linear chain without recursion overflow
GIVEN a linear chain of 2,500 tasks (`t0000` -> `t0001` -> ... -> `t2499`) with `max_steps=10_000`
WHEN `compile_execution_plan(tasks)` is called
THEN it succeeds without `RecursionError` and returns `layer_count=2500`.

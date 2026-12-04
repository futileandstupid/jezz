# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a deterministic, bounded DAG topological execution planner targeting Python 3.14. Given a collection of task specifications with explicit upstream dependencies, it validates graph integrity and compiles an `ExecutionPlan` containing the unique lexicographically smallest Kahn topological order and the critical-path node depth (`layer_count`), strictly using iterative algorithms with bounded step execution.

## 2. Package & Public API Contract

### 2.1 Package Layout

- `src/topo_planner/__init__.py`
- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

### 2.2 Public Types & Signatures

#### `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field

class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)

class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

#### `src/topo_planner/planner.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    ...
```

## 3. Persona User Stories

### US-1: Deterministic Execution Ordering
As a workflow orchestration engineer, I want to compile a set of dependent tasks into a unique, lexicographically smallest topological execution order, so that pipeline scheduling is completely deterministic across runs regardless of input ordering.

### US-2: Critical-Path Depth Reporting
As a build system architect, I want the compiled execution plan to include the exact critical-path node depth (`layer_count`), so that I can measure the minimum number of sequential execution layers required under unbounded parallelism.

### US-3: Strict Graph & Input Validation
As a platform reliability engineer, I want invalid task graphs (empty inputs, duplicate task IDs, missing dependency targets, self-loops, cycles, or unexpected fields) to fail fast with descriptive errors, so that broken DAG configurations never silently produce partial or corrupt schedules.

### US-4: Bounded Iterative Execution
As a security and stability engineer, I want topological compilation and depth calculation to run iteratively within a configurable `max_steps` iteration budget (`1..1_000_000`), so that deep or large graphs cannot trigger stack overflows or unbounded CPU loops.

## 4. Functional & Non-Functional Requirements (EARS)

### 4.1 Data Contracts (`contracts.py`)

- **REQ-01**: THE SYSTEM SHALL define `TaskSpec(BaseModel)` with `task_id: str` constrained to length `1..128` inclusive and `depends_on: tuple[str, ...] = ()` constrained to length `0..128` inclusive.
- **REQ-02**: THE SYSTEM SHALL define `ExecutionPlan(BaseModel)` with `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (minimum `1`).
- **REQ-03**: WHEN unexpected or extra fields are supplied to `TaskSpec` or `ExecutionPlan`, THE SYSTEM SHALL reject validation via `ConfigDict(extra="forbid")`.
- **REQ-04**: THE SYSTEM SHALL target Python 3.14 with explicit type annotations on all public and internal functions and methods.

### 4.2 Input & Graph Validation (`planner.py`)

- **REQ-05**: WHEN `max_steps` is outside the inclusive integer range `1..1_000_000` (or is a boolean), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-06**: WHEN `tasks` is empty (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-07**: WHEN two or more `TaskSpec` entries share the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the duplicate `task_id`.
- **REQ-08**: WHEN any `TaskSpec` declares a `depends_on` entry that does not match any `task_id` in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the unknown dependency ID.
- **REQ-09**: WHEN any `TaskSpec` lists its own `task_id` in `depends_on` (self-loop), THE SYSTEM SHALL raise a descriptive `ValueError` identifying the self-looping task.
- **REQ-10**: WHEN the dependency graph contains any cycle of length >= 2, THE SYSTEM SHALL raise a descriptive `ValueError` indicating a cycle was detected.

### 4.3 Deterministic Topological Ordering & Critical-Path Depth

- **REQ-11**: WHEN `tasks` forms a valid non-empty DAG, THE SYSTEM SHALL execute Kahn's algorithm using a min-heap (priority queue) that always pops the lexicographically smallest ready `task_id`, producing the unique lexicographically smallest topological order in `ExecutionPlan.ordered_task_ids`.
- **REQ-12**: WHEN a task lists the same dependency ID multiple times in `depends_on`, THE SYSTEM SHALL deduplicate the dependency edges per task so in-degree accounting and topological resolution remain exact.
- **REQ-13**: WHEN computing `ExecutionPlan.layer_count`, THE SYSTEM SHALL compute each node's depth iteratively without recursion as `depth(t) = 1` if `deps(t)` is empty, otherwise `depth(t) = 1 + max_{d in deps(t)} depth(d)`, and set `layer_count = max_{t in tasks} depth(t)`.
- **REQ-14**: WHEN no task in `tasks` has any dependencies, THE SYSTEM SHALL emit `layer_count == 1`.

### 4.4 Bounded Execution & Fault Handling

- **REQ-15**: THE SYSTEM SHALL track loop iterations across graph construction and Kahn traversal; WHEN cumulative loop iterations exceed `max_steps`, THE SYSTEM SHALL immediately abort and raise a descriptive `ValueError`.
- **REQ-16**: THE SYSTEM SHALL NOT use recursion for graph traversal, cycle detection, or critical-path depth calculation.
- **REQ-17**: THE SYSTEM SHALL NOT silently swallow exceptions.

## 5. Acceptance Scenarios

#### Scenario: Independent tasks produce lexicographical order and layer_count of 1
- **GIVEN** three `TaskSpec` items with `task_id` values `"task_c"`, `"task_a"`, and `"task_b"`, each with empty `depends_on=()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("task_a", "task_b", "task_c"), layer_count=1)`

#### Scenario: Diamond DAG produces unique lexicographically smallest Kahn order and exact critical-path depth
- **GIVEN** tasks `"d"` (depends on `"b"`, `"c"`), `"c"` (depends on `"a"`), `"b"` (depends on `"a"`), and `"a"` (no dependencies)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c", "d"), layer_count=3)`

#### Scenario: Lexicographical tie-breaking picks smallest newly unlocked task over larger previously ready task
- **GIVEN** tasks `"z"` (no deps), `"b"` (no deps), and `"a"` (depends on `"b"`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `"b"` is popped before `"z"`, unlocking `"a"`, which is then popped before `"z"`, returning `ExecutionPlan(ordered_task_ids=("b", "a", "z"), layer_count=2)`

#### Scenario: Asymmetric DAG computes critical-path depth as maximum path node count
- **GIVEN** tasks `"root"` (no deps), `"short"` (depends on `"root"`), `"m1"` (depends on `"root"`), `"m2"` (depends on `"m1"`), and `"sink"` (depends on `"short"`, `"m2"`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `layer_count` is `4` (`root -> m1 -> m2 -> sink`) and all dependencies precede their dependents in `ordered_task_ids`

#### Scenario: Duplicate dependency entries on a single task are handled cleanly
- **GIVEN** tasks `"a"` (no deps) and `"b"` (depends on `("a", "a")`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`

#### Scenario: Empty tasks tuple is rejected
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` indicating that `tasks` must not be empty

#### Scenario: Duplicate task_id is rejected
- **GIVEN** two `TaskSpec` entries both having `task_id="dup"`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` identifying the duplicate `task_id`

#### Scenario: Unknown depends_on ID is rejected
- **GIVEN** a `TaskSpec(task_id="a", depends_on=("missing",))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` identifying `"missing"` as an unknown dependency

#### Scenario: Self-loop is rejected
- **GIVEN** a `TaskSpec(task_id="a", depends_on=("a",))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` identifying the self-loop on `"a"`

#### Scenario: Multi-node cycle is rejected
- **GIVEN** tasks `"a"` (depends on `"b"`) and `"b"` (depends on `"a"`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` indicating a dependency cycle

#### Scenario: Out-of-range max_steps is rejected
- **GIVEN** a valid task tuple and `max_steps=0` or `max_steps=1_000_001`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** it raises `ValueError` stating `max_steps` must be within `1..1_000_000`

#### Scenario: Exceeding max_steps iteration budget raises ValueError
- **GIVEN** a valid DAG whose compilation requires more than `max_steps` loop iterations (e.g., 10 tasks with `max_steps=5`)
- **WHEN** `compile_execution_plan(tasks, max_steps=5)` is called
- **THEN** it raises `ValueError` indicating `max_steps` was exceeded

#### Scenario: Deep linear chain executes iteratively without recursion limits
- **GIVEN** a linear chain of 1,500 tasks (`t0000 <- t0001 <- ... <- t1499`) exceeding Python's default recursion limit
- **WHEN** `compile_execution_plan(tasks, max_steps=20_000)` is called
- **THEN** it succeeds without `RecursionError` and returns `layer_count == 1500`

#### Scenario: Pydantic contract bounds and extra-field rejection
- **GIVEN** invalid `TaskSpec` inputs: empty `task_id=""`, `task_id` of length 129, `depends_on` of length 129, or an unexpected keyword argument `extra_field="x"`
- **WHEN** `TaskSpec(...)` is instantiated
- **THEN** Pydantic raises `ValidationError`

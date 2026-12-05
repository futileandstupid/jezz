# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a deterministic, bounded-execution topological task planner targeting Python 3.14. It validates directed acyclic task graphs (`TaskSpec`), rejects malformed or cyclic graphs and excessive iteration counts, and compiles an `ExecutionPlan` containing the unique lexicographically smallest Kahn topological ordering and the critical-path node depth (`layer_count`) computed without unbounded recursion.

## 2. Package Layout & Public API Signatures

### 2.1 Package Paths

- `src/topo_planner/__init__.py` (re-exports `TaskSpec`, `ExecutionPlan`, `compile_execution_plan`)
- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

### 2.2 Public Data Contracts (`src/topo_planner/contracts.py`)

All Pydantic models MUST reject unexpected fields (`ConfigDict(extra="forbid")`) in accordance with Article IV.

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

### 2.3 Public Planner Function (`src/topo_planner/planner.py`)

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    ...
```

## 3. User Stories

### US-1: Deterministic Topological Compilation
As a build pipeline engineer, I want to compile a tuple of `TaskSpec` definitions into a deterministic `ExecutionPlan`, so that independent runs with the same task graph always execute tasks in the exact same lexicographically smallest valid order.

### US-2: Critical-Path Depth Reporting
As a scheduler operator, I want the `ExecutionPlan` to report the critical-path node depth (`layer_count`), so that I can determine the minimum number of sequential execution waves required to complete the workflow without risking recursion-limit crashes on deep graphs.

### US-3: Strict Graph & Contract Validation
As a platform maintainer, I want `topo_planner` to strictly validate model schemas and reject empty inputs, duplicate task IDs, unknown dependencies, self-loops, and dependency cycles with descriptive `ValueError` exceptions, so that invalid workflows fail fast before execution.

### US-4: Bounded Execution Guard
As a reliability engineer, I want `compile_execution_plan` to enforce an explicit `max_steps` iteration bound (`1..1_000_000`), so that pathological or unexpectedly large graph traversals terminate deterministically with a `ValueError` rather than hanging.

## 4. Requirements (EARS)

### 4.1 Data Contract Requirements

- **REQ-001**: THE SYSTEM SHALL define `TaskSpec(BaseModel)` in `src/topo_planner/contracts.py` with `task_id: str` constrained to length `1..128` inclusive and `depends_on: tuple[str, ...] = ()` constrained to length `0..128` inclusive.
- **REQ-002**: THE SYSTEM SHALL define `ExecutionPlan(BaseModel)` in `src/topo_planner/contracts.py` with `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (`>= 1`).
- **REQ-003**: WHEN a caller instantiates `TaskSpec` or `ExecutionPlan` with unexpected/extra fields or malformed types, THE SYSTEM SHALL reject the input with a Pydantic `ValidationError`.

### 4.2 Input & Graph Validation Requirements

- **REQ-004**: WHEN `compile_execution_plan` is called with an empty `tasks` tuple (`len(tasks) == 0`), THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-005**: WHEN `compile_execution_plan` is called with `max_steps` outside the closed integer range `1..1_000_000` (or a `bool` value), THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-006**: WHEN `tasks` contains two or more `TaskSpec` entries with the same `task_id`, THE SYSTEM SHALL raise `ValueError` identifying the duplicate `task_id`.
- **REQ-007**: WHEN any task lists its own `task_id` in `depends_on`, THE SYSTEM SHALL raise `ValueError` identifying the self-loop.
- **REQ-008**: WHEN any task lists a `depends_on` ID that does not match any `task_id` in `tasks`, THE SYSTEM SHALL raise `ValueError` identifying the unknown dependency.
- **REQ-009**: WHEN the dependency graph contains a cycle of length `>= 2` (whether involving all tasks or a subset of tasks), THE SYSTEM SHALL raise `ValueError` indicating a dependency cycle was detected.
- **REQ-010**: WHEN a task lists the same valid `depends_on` ID multiple times within its `depends_on` tuple, THE SYSTEM SHALL deduplicate the dependency edge during graph construction so in-degree and depth calculations remain exact.

### 4.3 Ordering, Depth & Bounded Execution Requirements

- **REQ-011**: WHEN the task graph is a valid DAG, THE SYSTEM SHALL emit `ordered_task_ids` as the unique lexicographically smallest Kahn topological order by always selecting and popping the lexicographically smallest ready `task_id` (using a min-heap priority queue).
- **REQ-012**: WHEN the task graph has no dependencies (all `depends_on` are empty), THE SYSTEM SHALL set `layer_count` to `1`.
- **REQ-013**: WHEN the task graph contains dependencies, THE SYSTEM SHALL compute `depth(t) = 1` if `deps(t)` is empty, else `1 + max(depth(d) for d in deps(t))`, and set `layer_count = max(depth(t) for t in tasks)` iteratively in topological order without recursion.
- **REQ-014**: WHILE executing loops inside `compile_execution_plan` (graph construction, edge processing, and Kahn traversal), THE SYSTEM SHALL track loop iterations against `max_steps` and WHEN the iteration count exceeds `max_steps`, THE SYSTEM SHALL immediately raise `ValueError` indicating the `max_steps` bound was exceeded.
- **REQ-015**: THE SYSTEM SHALL NOT silently swallow exceptions or use recursive graph traversal for topological sorting or depth calculation.

## 5. Acceptance Scenarios

#### Scenario: Independent tasks emit lexicographical order and layer_count 1
- **GIVEN** `tasks = (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b"))`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)`

#### Scenario: Linear dependency chain computes exact order and critical-path depth
- **GIVEN** `tasks` where `"step3"` depends on `("step2",)`, `"step2"` depends on `("step1",)`, and `"step1"` has no dependencies
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("step1", "step2", "step3"), layer_count=3)`

#### Scenario: Lexicographically smallest Kahn order tie-breaking across ready tasks
- **GIVEN** `tasks` where `"b"` has no dependencies, `"d"` has no dependencies, `"a"` depends on `("b",)`, and `"c"` depends on `("b",)`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** `"b"` is popped before `"d"`, unlocking `"a"` and `"c"`, so the min-heap next pops `"a"`, then `"c"`, then `"d"`, yielding `ordered_task_ids == ("b", "a", "c", "d")` and `layer_count == 2`

#### Scenario: Diamond and asymmetric DAG critical-path layer_count
- **GIVEN** a DAG with `"a" -> "b" -> "c" -> "e"` and `"a" -> "d" -> "e"`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** `ordered_task_ids` is `("a", "b", "c", "d", "e")` and `layer_count` is `4`

#### Scenario: Duplicate dependency entries on a single task are handled cleanly
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="b", depends_on=("a", "a")))`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`

#### Scenario: Reject empty tasks tuple
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** it raises `ValueError`

#### Scenario: Reject duplicate task IDs
- **GIVEN** `tasks = (TaskSpec(task_id="dup"), TaskSpec(task_id="dup"))`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** it raises `ValueError`

#### Scenario: Reject unknown depends_on ID
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** it raises `ValueError`

#### Scenario: Reject self-loop
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** it raises `ValueError`

#### Scenario: Reject dependency cycle
- **GIVEN** `tasks` containing a cycle `"a" -> "b" -> "c" -> "a"` alongside an acyclic node `"root"`
- **WHEN** `compile_execution_plan(tasks)` is invoked
- **THEN** it raises `ValueError`

#### Scenario: Reject out-of-range max_steps
- **GIVEN** valid `tasks` and `max_steps = 0` or `max_steps = 1_000_001` or `max_steps = True`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is invoked
- **THEN** it raises `ValueError`

#### Scenario: Reject execution exceeding max_steps iterations
- **GIVEN** a valid graph requiring more loop iterations than `max_steps` (e.g., 5 tasks with `max_steps=3`)
- **WHEN** `compile_execution_plan(tasks, max_steps=3)` is invoked
- **THEN** it raises `ValueError`

#### Scenario: Deep linear chain executes iteratively without recursion error
- **GIVEN** a linear chain of 1,500 tasks (exceeding Python's default recursion limit of 1,000)
- **WHEN** `compile_execution_plan(tasks, max_steps=50_000)` is invoked
- **THEN** it succeeds and returns `layer_count == 1500` with tasks ordered from root to leaf

#### Scenario: Model schema validation enforces field bounds and forbids extras
- **GIVEN** `TaskSpec(task_id="")`, `TaskSpec(task_id="x" * 129)`, `TaskSpec(task_id="a", depends_on=tuple(f"d{i}" for i in range(129)))`, or `TaskSpec(task_id="a", unknown_field=1)`
- **WHEN** the model is instantiated
- **THEN** Pydantic raises `ValidationError`

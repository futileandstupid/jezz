# Specification: topo_planner

## 1. Overview

The `topo_planner` package provides deterministic topological execution planning for directed acyclic task graphs (DAGs). Given a non-empty tuple of `TaskSpec` definitions, `compile_execution_plan` validates graph integrity, enforces bounded iteration execution, computes the unique lexicographically smallest Kahn topological order, and calculates the critical-path node depth (`layer_count`) iteratively without unbounded recursion.

## 2. Package & Public API Signatures

Target Python version: **Python 3.14**

### Files
- `src/topo_planner/__init__.py` (optional package export)
- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

### `src/topo_planner/contracts.py`
```python
from pydantic import BaseModel, ConfigDict, Field

class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)

class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

### `src/topo_planner/planner.py`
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

### US-1: Deterministic Task Ordering
As a workflow orchestration engineer, I want to compile a set of task specifications into a deterministic topological order, so that independent tasks execute in a predictable, reproducible sequence across runs.

### US-2: Critical-Path Depth Calculation
As a capacity planner, I want the compiled execution plan to report the critical-path node depth (`layer_count`), so that I know the minimum number of sequential execution layers required to complete all tasks.

### US-3: Graph & Input Validation
As a platform reliability engineer, I want invalid task graphs (empty inputs, duplicate IDs, unknown dependencies, self-loops, cycles) and invalid bounds (`max_steps`) to be rejected immediately with `ValueError`, so that malformed or non-terminating workflows fail fast.

### US-4: Bounded Execution Guarantee
As a systems operator, I want topological compilation and depth calculation to run iteratively within an explicit `max_steps` iteration budget without unbounded recursion, so that large or adversarial graphs cannot cause stack overflows or runaway loops.

## 4. EARS Requirements

### Contract & Model Validation
- **REQ-01:** WHEN a `TaskSpec` is instantiated with `task_id` length less than `1` or greater than `128`, THE SYSTEM SHALL raise a validation error.
- **REQ-02:** WHEN a `TaskSpec` is instantiated with `depends_on` containing more than `128` entries, THE SYSTEM SHALL raise a validation error.
- **REQ-03:** WHEN `TaskSpec` or `ExecutionPlan` receives unexpected extra fields, THE SYSTEM SHALL reject them (`extra="forbid"`).

### Input & Bound Validation
- **REQ-04:** WHEN `compile_execution_plan` is called with `max_steps < 1` or `max_steps > 1_000_000`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-05:** WHEN `compile_execution_plan` is called with an empty `tasks` tuple (`len(tasks) == 0`), THE SYSTEM SHALL raise `ValueError`.
- **REQ-06:** WHEN `tasks` contains two or more `TaskSpec` items with the same `task_id`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-07:** WHEN any `TaskSpec.depends_on` references a `task_id` not present in `tasks`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-08:** WHEN any `TaskSpec.depends_on` references its own `task_id` (self-loop), THE SYSTEM SHALL raise `ValueError`.

### Graph Compilation, Cycle Detection & Bounded Steps
- **REQ-09:** WHEN the dependency graph contains a cycle of length >= 2, THE SYSTEM SHALL detect that not all tasks can be scheduled and raise `ValueError`.
- **REQ-10:** WHEN loop iterations during graph compilation exceed `max_steps`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-11:** WHEN multiple tasks are simultaneously ready (in-degree `0`), THE SYSTEM SHALL always select and emit the lexicographically smallest ready `task_id` next (Kahn's algorithm with a min-heap).
- **REQ-12:** WHEN a task has duplicate entries of the same valid dependency in `depends_on`, THE SYSTEM SHALL deduplicate dependency edges per task so in-degree counts and depth calculations remain exact.
- **REQ-13:** WHEN no dependencies exist in the graph, THE SYSTEM SHALL return `layer_count == 1`.
- **REQ-14:** WHEN dependencies exist in a valid DAG, THE SYSTEM SHALL compute `layer_count` iteratively in topological order as `max_t(depth(t))`, where `depth(t) = 1` if `deps(t)` is empty and `1 + max_{d in deps(t)} depth(d)` otherwise, without using recursion.

## 5. Acceptance Scenarios

#### Scenario: Single task with no dependencies
- **GIVEN** `tasks = (TaskSpec(task_id="alpha"),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("alpha",), layer_count=1)`

#### Scenario: Multiple independent tasks emit lexicographically smallest order
- **GIVEN** `tasks = (TaskSpec(task_id="charlie"), TaskSpec(task_id="alpha"), TaskSpec(task_id="bravo"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("alpha", "bravo", "charlie"), layer_count=1)`

#### Scenario: Diamond DAG produces lexicographical Kahn order and critical-path depth
- **GIVEN** `a` (no deps), `c` depends on `("a",)`, `b` depends on `("a",)`, and `d` depends on `("c", "b")`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("a", "b", "c", "d")` and `layer_count` is `3`

#### Scenario: Asymmetric DAG computes true critical-path node depth
- **GIVEN** `a` -> `b` -> `c` -> `d` (depth 4) and an independent branch `e` -> `f` (depth 2)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `layer_count` is `4` and `ordered_task_ids` respects all dependencies with tie-breaking by lexicographical `task_id` (`("a", "b", "c", "d", "e", "f")`)

#### Scenario: Duplicate dependency IDs in a single task are deduplicated
- **GIVEN** `a` (no deps) and `b` with `depends_on=("a", "a")`
- **WHEN** `compile_execution_plan((a, b))` is called
- **THEN** it succeeds and returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`

#### Scenario: Empty tasks tuple is rejected
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`

#### Scenario: Duplicate task_id is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`

#### Scenario: Unknown dependency ID is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`

#### Scenario: Self-loop is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`

#### Scenario: Multi-node cycle is rejected
- **GIVEN** `a` depends on `b` and `b` depends on `a`
- **WHEN** `compile_execution_plan((a, b))` is called
- **THEN** it raises `ValueError`

#### Scenario: Invalid max_steps bounds are rejected
- **GIVEN** `max_steps = 0` or `max_steps = 1_000_001`
- **WHEN** `compile_execution_plan((TaskSpec(task_id="a"),), max_steps=max_steps)` is called
- **THEN** it raises `ValueError`

#### Scenario: Execution exceeding max_steps is rejected
- **GIVEN** a valid graph with 3 tasks and `max_steps = 2`
- **WHEN** `compile_execution_plan(tasks, max_steps=2)` is called
- **THEN** it raises `ValueError`

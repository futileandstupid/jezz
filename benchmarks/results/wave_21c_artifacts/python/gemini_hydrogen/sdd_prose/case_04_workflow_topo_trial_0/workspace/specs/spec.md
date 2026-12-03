# Specification: topo_planner

## 1. Overview

`topo_planner` is a Python 3.14 package that validates directed acyclic task dependency graphs and compiles deterministic execution plans. Given a tuple of `TaskSpec` definitions, `compile_execution_plan` validates structural and bounding invariants, computes the unique lexicographically smallest Kahn topological order, and calculates the critical-path node depth (`layer_count`) iteratively without unbounded recursion.

## 2. Package Structure & Public Signatures

### Modules
- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

### Exact Public Types & Function Signatures

#### `src/topo_planner/contracts.py`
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

#### `src/topo_planner/planner.py`
```python
from topo_planner.contracts import ExecutionPlan, TaskSpec


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan: ...
```

## 3. Persona User Stories

- **US-1 (Pipeline Orchestrator):** As a pipeline orchestrator, I want to define tasks with explicit `task_id` and `depends_on` declarations using validated Pydantic models, so that malformed or unexpected task fields are rejected before planning begins.
- **US-2 (Build System Engineer):** As a build system engineer, I want `compile_execution_plan` to return a deterministic, lexicographically smallest Kahn topological order, so that independent tasks always execute in a reproducible order across runs.
- **US-3 (Scheduler Architect):** As a scheduler architect, I want `ExecutionPlan.layer_count` to report the critical-path node depth (`1` when no dependencies exist, else `max_t(1 + max_{d in deps(t)} depth(d))`) computed iteratively, so that deep DAGs never trigger Python recursion-limit failures.
- **US-4 (Platform Reliability Engineer):** As a platform reliability engineer, I want `compile_execution_plan` to reject empty task tuples, duplicate `task_id`s, unknown `depends_on` references, self-loops, cycles, and traversals exceeding `max_steps`, so that invalid or runaway graphs fail fast with descriptive `ValueError` exceptions.

## 4. EARS Requirements

### Data Modeling & Input Validation
- **REQ-1:** WHEN a `TaskSpec` is instantiated, THE SYSTEM SHALL enforce `task_id` as a `str` of length `1..128`, `depends_on` as a `tuple[str, ...]` (default `()`) of length `0..128`, and reject unexpected extra fields.
- **REQ-2:** WHEN an `ExecutionPlan` is instantiated, THE SYSTEM SHALL store `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (`>= 1`), and reject unexpected extra fields.
- **REQ-3:** WHEN `compile_execution_plan` is called with an empty `tasks` tuple (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-4:** WHEN `compile_execution_plan` is called with `max_steps < 1` or `max_steps > 1_000_000`, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Graph Integrity & Bounded Execution
- **REQ-5:** WHEN `tasks` contains duplicate `task_id` values, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-6:** WHEN any `TaskSpec.depends_on` contains an ID not present among the defined `task_id`s, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-7:** WHEN any `TaskSpec.depends_on` references its own `task_id` (self-loop), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-8:** WHEN the dependency graph contains a cycle of length >= 2, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-9:** WHEN graph construction or topological traversal exceeds `max_steps` loop iterations, THE SYSTEM SHALL raise a descriptive `ValueError`.

### Topological Ordering & Critical-Path Depth
- **REQ-10:** WHEN the dependency graph is a valid DAG within `max_steps`, THE SYSTEM SHALL compute `ordered_task_ids` as the unique lexicographically smallest Kahn topological order by always popping the lexicographically smallest ready `task_id` (using a min-heap).
- **REQ-11:** WHEN the dependency graph has no dependencies, THE SYSTEM SHALL set `layer_count` to `1`.
- **REQ-12:** WHEN the dependency graph has dependencies, THE SYSTEM SHALL compute `layer_count` iteratively in topological order as `max_t(1 + max_{d in deps(t)} depth(d))` without using recursion.

## 5. Acceptance Scenarios

#### Scenario: Valid DAG produces lexicographically smallest Kahn order and critical-path depth
- **GIVEN** `tasks = (TaskSpec(task_id="c", depends_on=("a",)), TaskSpec(task_id="b", depends_on=()), TaskSpec(task_id="a", depends_on=()), TaskSpec(task_id="d", depends_on=("b", "c")))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c", "d"), layer_count=3)`

#### Scenario: Independent tasks yield layer_count of 1 in lexicographical order
- **GIVEN** `tasks = (TaskSpec(task_id="zeta"), TaskSpec(task_id="alpha"), TaskSpec(task_id="mu"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("alpha", "mu", "zeta"), layer_count=1)`

#### Scenario: Empty tasks tuple is rejected
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Out-of-range max_steps is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a"),)` and `max_steps = 0` or `max_steps = 1_000_001`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Duplicate task_id is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a", depends_on=()))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Unknown depends_on ID is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Self-loop is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Multi-node cycle is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("a",)))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Execution exceeding max_steps loop iterations is rejected
- **GIVEN** a valid DAG with 5 tasks and `max_steps = 2`
- **WHEN** `compile_execution_plan(tasks, max_steps=2)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Duplicate dependency entries on a single task are handled cleanly
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="b", depends_on=("a", "a")))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`

#### Scenario: Deep linear chain exceeds Python default recursion limit without failing
- **GIVEN** a linear dependency chain of 2,500 tasks within `max_steps = 10_000`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it completes iteratively and returns `layer_count == 2500`

# Specification: `topo_planner`

## 1. Overview

The `topo_planner` package provides deterministic, bounded topological execution planning for directed acyclic task graphs (DAGs) targeting Python 3.14 and Pydantic v2.

### Target Package Layout
- `src/topo_planner/contracts.py`: Pydantic data contracts (`TaskSpec`, `ExecutionPlan`).
- `src/topo_planner/planner.py`: Deterministic Kahn topological compiler (`compile_execution_plan`).
- `tests/test_topo_planner.py`: `pytest` unit test suite covering normal flows, determinism, layer depth calculation, and error/bound rejections.

---

## 2. Exact Public Signatures & Contracts

### `src/topo_planner/contracts.py`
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

### `src/topo_planner/planner.py`
```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan: ...
```

---

## 3. Persona User Stories

- **US-1 (Workflow Orchestrator):** As a workflow orchestrator, I want to define tasks and their upstream dependencies using validated `TaskSpec` models, so that malformed task identifiers or dependency lists are rejected before planning.
- **US-2 (Build System Engineer):** As a build system engineer, I want `compile_execution_plan` to emit the unique lexicographically smallest topological order, so that execution plans are 100% deterministic across runs regardless of input task order.
- **US-3 (Pipeline Scheduler):** As a pipeline scheduler, I want `ExecutionPlan.layer_count` to report the critical-path node depth without unbounded recursion, so that I know the minimum parallel wave count even for deep graphs.
- **US-4 (Platform Reliability Engineer):** As a platform reliability engineer, I want `compile_execution_plan` to reject empty inputs, duplicate IDs, unknown dependencies, self-loops, cycles, and excessive iterations (`max_steps`), so that invalid or runaway graphs fail fast with descriptive `ValueError` exceptions.

---

## 4. EARS Requirements

### Data Contracts & Input Validation
- **REQ-01:** WHEN constructing `TaskSpec`, THE SYSTEM SHALL enforce `task_id` as a `str` with length `1..128`, `depends_on` as a `tuple[str, ...]` defaulting to `()` with length `0..128`, and reject unexpected extra fields.
- **REQ-02:** WHEN constructing `ExecutionPlan`, THE SYSTEM SHALL store `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (`>= 1`), and reject unexpected extra fields.
- **REQ-03:** WHEN `compile_execution_plan` is called with `max_steps` outside `1..1_000_000` (or non-integer/bool), THE SYSTEM SHALL raise `ValueError`.
- **REQ-04:** WHEN `compile_execution_plan` is called with an empty `tasks` tuple, THE SYSTEM SHALL raise `ValueError`.
- **REQ-05:** WHEN `tasks` contains duplicate `task_id` values, THE SYSTEM SHALL raise `ValueError`.
- **REQ-06:** WHEN any `TaskSpec.depends_on` references a `task_id` not present in `tasks`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-07:** WHEN any `TaskSpec.depends_on` contains its own `task_id` (a self-loop), THE SYSTEM SHALL raise `ValueError`.

### Graph Compilation, Determinism & Bounded Execution
- **REQ-08:** WHEN `tasks` forms a valid DAG, THE SYSTEM SHALL compute `ordered_task_ids` using Kahn's algorithm by repeatedly popping the lexicographically smallest ready `task_id` (e.g., via a min-heap).
- **REQ-09:** WHEN `tasks` contains duplicate dependency entries within the same `TaskSpec.depends_on` (e.g., `depends_on=("a", "a")`), THE SYSTEM SHALL deduplicate edges per task when computing in-degrees and downstream adjacency so in-degree counts remain accurate.
- **REQ-10:** WHEN `tasks` contains a cycle of length >= 2, THE SYSTEM SHALL detect that not all tasks were emitted and raise `ValueError`.
- **REQ-11:** WHEN the total loop iterations across graph construction, Kahn traversal, or depth computation exceed `max_steps`, THE SYSTEM SHALL abort immediately and raise `ValueError`.
- **REQ-12:** WHEN `tasks` forms a valid DAG, THE SYSTEM SHALL compute `layer_count` iteratively in topological order (without recursion) as `1` when no dependencies exist, otherwise `max_t(1 + max_{d in deps(t)} depth(d))`.

---

## 5. Acceptance Scenarios

#### Scenario: Valid DAG produces lexicographically smallest Kahn order and critical-path depth
- **GIVEN** `tasks = (TaskSpec(task_id="c", depends_on=("a",)), TaskSpec(task_id="b"), TaskSpec(task_id="a"), TaskSpec(task_id="d", depends_on=("b", "c")))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c", "d"), layer_count=3)`.

#### Scenario: Independent tasks yield layer_count of 1 and lexicographical order
- **GIVEN** `tasks = (TaskSpec(task_id="z"), TaskSpec(task_id="m"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "m", "z"), layer_count=1)`.

#### Scenario: Empty tasks tuple is rejected
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Duplicate task_id is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a", depends_on=()))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Unknown dependency ID is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Self-loop is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Multi-node cycle is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("a",)))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: max_steps bounds exceeded or out-of-range
- **GIVEN** `max_steps = 0` or `max_steps = 1_000_001`, OR a valid graph whose processing requires more than `max_steps` iterations
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Deep linear chain computes layer_count iteratively without RecursionError
- **GIVEN** a linear chain of 2,000 tasks `t0 -> t1 -> ... -> t1999`
- **WHEN** `compile_execution_plan(tasks, max_steps=50_000)` is called
- **THEN** it succeeds without hitting Python's recursion limit and returns `layer_count == 2000`.

#### Scenario: TaskSpec field validation rejects invalid lengths and extra fields
- **GIVEN** `task_id=""` or `len(task_id) == 129` or `len(depends_on) == 129` or an unexpected keyword argument
- **WHEN** `TaskSpec(...)` is instantiated
- **THEN** a Pydantic `ValidationError` is raised.

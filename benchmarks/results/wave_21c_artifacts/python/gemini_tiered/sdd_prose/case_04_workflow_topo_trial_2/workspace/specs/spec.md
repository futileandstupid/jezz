# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a deterministic, bounded topological execution planner written for Python 3.14. Given a tuple of validated `TaskSpec` definitions, it validates graph integrity, enforces bounded loop execution via `max_steps`, computes the unique lexicographically smallest Kahn topological ordering, and calculates the critical-path node depth (`layer_count`) iteratively without recursion.

## 2. Package Layout & Public API Signatures

### Modules
- `src/topo_planner/contracts.py` — Pydantic v2 data contracts (`TaskSpec`, `ExecutionPlan`).
- `src/topo_planner/planner.py` — Bounded Kahn topological compiler (`compile_execution_plan`).
- `tests/test_topo_planner.py` — `pytest` unit test suite covering normal execution, determinism, critical-path depth, schema validation, and fault handling.

### Exact Public Signatures

```python
# src/topo_planner/contracts.py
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

```python
# src/topo_planner/planner.py
from topo_planner.contracts import ExecutionPlan, TaskSpec

def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    ...
```

## 3. Persona User Stories

- **US-1 (Workflow Orchestrator)**: As a workflow orchestrator, I want to compile a set of tasks and their dependencies into the unique lexicographically smallest topological execution order, so that execution is 100% deterministic across runs regardless of input ordering.
- **US-2 (Capacity Planner)**: As a capacity planner, I want the execution plan to report the critical-path node depth (`layer_count`), so that I can determine the minimum number of sequential stages required to complete the workflow.
- **US-3 (Platform Engineer)**: As a platform engineer, I want invalid inputs (empty task sets, duplicate task IDs, unknown dependencies, self-loops, cycles, out-of-range `max_steps`, and unexpected JSON fields) to fail fast with descriptive `ValueError` or Pydantic `ValidationError` exceptions, so that malformed DAGs never silently corrupt execution.
- **US-4 (Reliability Engineer)**: As a reliability engineer, I want graph compilation to run iteratively with a strict `max_steps` loop-iteration guard and no unbounded recursion, so that deep or pathological graphs cannot cause stack overflows or runaway CPU consumption.

## 4. Functional & Non-Functional Requirements (EARS)

### Data Contracts (`contracts.py`)
- **REQ-01**: THE SYSTEM SHALL define `TaskSpec(BaseModel)` with `task_id: str` constrained to length `1..128` inclusive and `depends_on: tuple[str, ...] = ()` constrained to length `0..128` inclusive.
- **REQ-02**: THE SYSTEM SHALL define `ExecutionPlan(BaseModel)` with `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (`>= 1`).
- **REQ-03**: WHEN unexpected or malformed fields are provided to `TaskSpec` or `ExecutionPlan`, THE SYSTEM SHALL reject them via `ConfigDict(extra="forbid")`.

### Input Validation (`planner.py`)
- **REQ-04**: WHEN `max_steps` is not an integer within `1..1_000_000` inclusive (including boolean values or values `< 1` or `> 1_000_000`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-05**: WHEN `tasks` is empty (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-06**: WHEN two or more `TaskSpec` items share the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the duplicate `task_id`.
- **REQ-07**: WHEN any `task_id` lists itself in `depends_on`, THE SYSTEM SHALL raise a descriptive `ValueError` indicating a self-loop.
- **REQ-08**: WHEN any entry in `depends_on` does not correspond to a `task_id` present in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the unknown dependency.
- **REQ-09**: WHEN a task lists the same dependency ID more than once in `depends_on`, THE SYSTEM SHALL deduplicate the edge internally so in-degree counts remain accurate.

### Topological Ordering, Critical Path & Bounded Execution (`planner.py`)
- **REQ-10**: WHEN all tasks form a valid DAG, THE SYSTEM SHALL emit `ordered_task_ids` as the unique lexicographically smallest Kahn topological ordering by maintaining ready (zero in-degree) tasks in a min-heap and always popping the lexicographically smallest `task_id`.
- **REQ-11**: WHEN no dependencies exist among tasks, THE SYSTEM SHALL set `layer_count` to `1`.
- **REQ-12**: WHEN dependencies exist among tasks, THE SYSTEM SHALL compute `layer_count` iteratively as `max_t(depth(t))` where `depth(t) = 1` if `deps(t)` is empty and `depth(t) = 1 + max_{d in deps(t)} depth(d)` otherwise, without recursion.
- **REQ-13**: WHEN the dependency graph contains any cycle (fewer than `len(tasks)` tasks are emitted after the ready queue empties), THE SYSTEM SHALL raise a descriptive `ValueError` indicating a cycle.
- **REQ-14**: WHEN the total number of bounded loop iterations across graph construction and Kahn traversal exceeds `max_steps`, THE SYSTEM SHALL immediately abort and raise a descriptive `ValueError` indicating that `max_steps` was exceeded.
- **REQ-15**: THE SYSTEM SHALL perform all graph validation, topological sorting, and depth computation iteratively without unbounded recursion.

## 5. Acceptance Scenarios

#### Scenario: Independent tasks emit lexicographical order with layer_count 1
- **GIVEN** `tasks = (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)`

#### Scenario: Lexicographically smallest Kahn tie-breaking with dependencies
- **GIVEN** a DAG where `"d"` depends on `("b", "c")`, `"b"` depends on `("a",)`, and `"e"` has no dependencies
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** the ready queue pops `"a"`, unlocks `"b"`, pops `"b"`, pops `"c"`, unlocks `"d"`, pops `"d"`, then pops `"e"`
- **AND** returns `ExecutionPlan(ordered_task_ids=("a", "b", "c", "d", "e"), layer_count=3)`

#### Scenario: Critical-path layer_count on diamond and uneven DAGs
- **GIVEN** a DAG with `"start"` -> `"fast"` -> `"end"` and `"start"` -> `"mid1"` -> `"mid2"` -> `"end"`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `layer_count` is `4` (critical path `start -> mid1 -> mid2 -> end`)

#### Scenario: Duplicate dependency entries within a single task
- **GIVEN** `TaskSpec(task_id="a")` and `TaskSpec(task_id="b", depends_on=("a", "a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** the duplicate edge is deduplicated and it returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`

#### Scenario: Reject empty task tuple
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Reject duplicate task_ids
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised mentioning the duplicate `task_id`

#### Scenario: Reject unknown dependency ID
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised mentioning the unknown dependency

#### Scenario: Reject self-loop
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised indicating a self-loop

#### Scenario: Reject multi-node cycle
- **GIVEN** `tasks` where `"a"` depends on `"b"` and `"b"` depends on `"a"`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised indicating a cycle

#### Scenario: Reject out-of-range max_steps
- **GIVEN** a valid task tuple and `max_steps = 0` or `max_steps = 1_000_001` or `max_steps = True`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Reject execution exceeding max_steps iterations
- **GIVEN** a chain of 10 tasks and `max_steps = 5`
- **WHEN** `compile_execution_plan(tasks, max_steps=5)` is called
- **THEN** a `ValueError` is raised indicating `max_steps` was exceeded

#### Scenario: Deep linear chain executes iteratively without recursion error
- **GIVEN** a linear dependency chain of 2,000 tasks (exceeding Python's default recursion limit of 1,000) and `max_steps = 20_000`
- **WHEN** `compile_execution_plan(tasks, max_steps=20_000)` is called
- **THEN** it succeeds without `RecursionError` and returns `layer_count == 2_000`

#### Scenario: Contract field length and strict schema validation
- **GIVEN** `TaskSpec` instantiated with `task_id=""`, `task_id="x" * 129`, `depends_on=("a",) * 129`, or an unexpected extra field `extra_field=1`
- **WHEN** the model is validated
- **THEN** Pydantic raises a `ValidationError`

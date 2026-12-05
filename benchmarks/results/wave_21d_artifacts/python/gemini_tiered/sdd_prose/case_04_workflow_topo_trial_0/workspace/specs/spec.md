# Specification: `topo_planner`

## 1. Overview

The `topo_planner` package provides a deterministic, bounded topological execution planner for directed acyclic task graphs (DAGs) targeting Python 3.14. Given a tuple of `TaskSpec` definitions, it validates all structural and input constraints, computes the unique lexicographically smallest Kahn topological ordering, and calculates the critical-path node depth (`layer_count`) iteratively without recursion.

## 2. Target Package Layout & Public API Signatures

### Package & File Paths
- `src/topo_planner/contracts.py` — Pydantic v2 data models (`TaskSpec`, `ExecutionPlan`).
- `src/topo_planner/planner.py` — Core planning engine (`compile_execution_plan`).
- `tests/test_topo_planner.py` — `pytest` unit test suite covering normal flows, determinism, depth calculations, and all error/boundary conditions.

### Exact Public Types & Function Signatures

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

### US-1: Deterministic Task Ordering
**As a** build and workflow orchestrator engineer,
**I want** `compile_execution_plan` to emit the unique lexicographically smallest Kahn topological order of tasks,
**so that** execution schedules are 100% reproducible across runs regardless of input task order.

### US-2: Critical-Path Layer Depth Computation
**As a** pipeline capacity planner,
**I want** the returned `ExecutionPlan` to include the exact critical-path node depth (`layer_count`) computed iteratively,
**so that** I can estimate minimum parallel execution stages without risking stack overflow on deep DAGs.

### US-3: Strict Input & Graph Validation
**As a** platform reliability engineer,
**I want** invalid task definitions, empty inputs, duplicate task IDs, unknown dependencies, self-loops, and dependency cycles to be rejected immediately with descriptive `ValueError` exceptions,
**so that** malformed workflows never reach execution or silently fail.

### US-4: Bounded Execution Guard
**As a** systems safety engineer,
**I want** `compile_execution_plan` to enforce a configurable `max_steps` iteration bound (`1..1_000_000`),
**so that** oversized or pathological graphs cannot cause unbounded CPU consumption.

## 4. EARS Functional & Non-Functional Requirements

### Data Contracts (`contracts.py`)
- **REQ-001**: THE SYSTEM SHALL define `TaskSpec(BaseModel)` with fields `task_id: str` (length `1..128` inclusive) and `depends_on: tuple[str, ...] = ()` (length `0..128` inclusive).
- **REQ-002**: THE SYSTEM SHALL define `ExecutionPlan(BaseModel)` with fields `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (`>= 1`).
- **REQ-003**: WHEN unexpected or extra fields are provided during `TaskSpec` or `ExecutionPlan` construction, THE SYSTEM SHALL reject the input with a validation error (`extra="forbid"`).
- **REQ-004**: WHEN `task_id` has length `< 1` or `> 128`, or when `depends_on` has length `> 128`, THE SYSTEM SHALL reject `TaskSpec` construction with a validation error.

### Input Validation (`planner.py`)
- **REQ-005**: WHEN `max_steps` is less than `1`, greater than `1_000_000`, or not a valid integer (including rejecting `bool`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-006**: WHEN `tasks` is empty (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-007**: WHEN two or more `TaskSpec` entries share the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the duplicate `task_id`.
- **REQ-008**: WHEN any `TaskSpec` lists its own `task_id` in `depends_on`, THE SYSTEM SHALL raise a descriptive `ValueError` indicating a self-loop.
- **REQ-009**: WHEN any `TaskSpec` references a dependency ID in `depends_on` that does not match any `task_id` in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the unknown dependency ID.
- **REQ-010**: WHEN a single `TaskSpec` lists the same dependency ID more than once in `depends_on`, THE SYSTEM SHALL treat repeated dependency edges as a single directed edge so in-degree counts and depth calculations remain exact.

### Topological Planning & Critical-Path Depth (`planner.py`)
- **REQ-011**: THE SYSTEM SHALL compute `ordered_task_ids` using Kahn's algorithm backed by a min-heap so that at every step the lexicographically smallest ready `task_id` (in-degree `0`) is popped next.
- **REQ-012**: WHEN all tasks have been processed, THE SYSTEM SHALL set `layer_count` to `1` if no dependencies exist, or otherwise `max_t(1 + max_{d in deps(t)} depth(d))` where `depth(t) = 1` for tasks with no dependencies and `depth(t) = 1 + max_{d in deps(t)} depth(d)` for tasks with dependencies, using exact integer arithmetic.
- **REQ-013**: THE SYSTEM SHALL compute both `ordered_task_ids` and `layer_count` iteratively without recursion.
- **REQ-014**: WHEN the task graph contains any directed cycle (leaving one or more tasks unvisited after the ready queue is exhausted), THE SYSTEM SHALL raise a descriptive `ValueError` indicating a cycle.
- **REQ-015**: WHEN the total number of loop iterations executed during graph construction or Kahn traversal exceeds `max_steps`, THE SYSTEM SHALL immediately abort and raise a descriptive `ValueError` indicating that `max_steps` was exceeded.

## 5. Acceptance Scenarios

#### Scenario: Single task with no dependencies
- **GIVEN** `tasks = (TaskSpec(task_id="build"),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("build",), layer_count=1)`.

#### Scenario: Independent tasks emitted in lexicographical order
- **GIVEN** `tasks = (TaskSpec(task_id="zeta"), TaskSpec(task_id="alpha"), TaskSpec(task_id="mid"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("alpha", "mid", "zeta"), layer_count=1)`.

#### Scenario: Diamond DAG with lexicographical tie-breaking and critical-path depth
- **GIVEN** tasks:
  - `TaskSpec(task_id="d", depends_on=("b", "c"))`
  - `TaskSpec(task_id="c", depends_on=("a",))`
  - `TaskSpec(task_id="b", depends_on=("a",))`
  - `TaskSpec(task_id="a")`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c", "d"), layer_count=3)`.

#### Scenario: Uneven parallel branches yield maximum critical-path depth
- **GIVEN** tasks where `a -> b -> c -> e` (depth 4) and `a -> d -> e` (depth 3)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("a", "b", "c", "d", "e")` (since after `a`, `b` < `d`, and after `b`, `c` < `d`) and `layer_count` is `4`.

#### Scenario: Duplicate dependency entries within a single task
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="b", depends_on=("a", "a")))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`.

#### Scenario: Reject empty task list
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject duplicate task IDs
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised mentioning the duplicate `task_id`.

#### Scenario: Reject unknown dependency ID
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised mentioning the unknown dependency ID.

#### Scenario: Reject self-loop
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised indicating a self-loop.

#### Scenario: Reject multi-node cycle
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("c",)), TaskSpec(task_id="c", depends_on=("a",)))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised indicating a cycle.

#### Scenario: Reject invalid `max_steps` bounds
- **GIVEN** valid `tasks = (TaskSpec(task_id="a"),)` and `max_steps = 0` or `max_steps = 1_000_001` or `max_steps = True`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** a `ValueError` is raised.

#### Scenario: Reject execution exceeding `max_steps`
- **GIVEN** a chain of 10 tasks and `max_steps = 5`
- **WHEN** `compile_execution_plan(tasks, max_steps=5)` is called
- **THEN** a `ValueError` is raised indicating the step limit was exceeded.

#### Scenario: Deep linear chain without recursion overflow
- **GIVEN** a linear chain of 2,000 tasks (`t0000 -> t0001 -> ... -> t1999`) with `max_steps = 20_000`
- **WHEN** `compile_execution_plan(tasks, max_steps=20_000)` is called
- **THEN** it succeeds iteratively and returns `layer_count == 2000` with `ordered_task_ids` in exact chain order.

#### Scenario: Reject invalid `TaskSpec` and extra fields
- **GIVEN** a `TaskSpec` payload with `task_id=""`, `task_id="x" * 129`, `depends_on=tuple(f"d{i}" for i in range(129))`, or an unexpected key `extra_field=1`
- **WHEN** constructing `TaskSpec(...)`
- **THEN** Pydantic raises `ValidationError`.

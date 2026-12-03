# Specification: `topo_planner`

## 1. Overview

The `topo_planner` package provides deterministic, bounded-execution topological task planning using Kahn's algorithm with lexicographical tie-breaking and iterative critical-path depth calculation.

### Package & Module Layout

- `src/topo_planner/__init__.py` (optional package export)
- `src/topo_planner/contracts.py` — Pydantic v2 data contracts (`TaskSpec`, `ExecutionPlan`)
- `src/topo_planner/planner.py` — Deterministic planner (`compile_execution_plan`)
- `tests/test_topo_planner.py` — `pytest` unit test suite

---

## 2. Public Signatures & Data Contracts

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

Constraints:
- `max_steps` MUST be an integer in the inclusive range `1..1_000_000`.
- Duplicate dependency entries within a single `TaskSpec.depends_on` (if any) MUST be deduplicated cleanly or handled without corrupting in-degrees.
- No unbounded recursion: critical-path depth (`layer_count`) MUST be computed iteratively.

---

## 3. Persona User Stories

- **US-1 (Pipeline Orchestrator):** As a workflow orchestrator, I want to compile a set of `TaskSpec` definitions into a deterministic `ExecutionPlan`, so that tasks always execute in a reproducible order regardless of input ordering.
- **US-2 (Platform Engineer):** As a platform engineer, I want invalid task graphs (empty inputs, duplicate task IDs, unknown dependencies, self-loops, cycles, or oversized graphs exceeding `max_steps`) to fail fast with descriptive `ValueError` exceptions, so that misconfigured pipelines are caught before execution.
- **US-3 (Capacity Planner):** As a capacity planner, I want the `ExecutionPlan` to report the critical-path node depth (`layer_count`), so that I can estimate the minimum sequential stages required to complete the workflow.

---

## 4. EARS Requirements

### Contract Validation
- **REQ-01:** WHEN `TaskSpec` is instantiated with a `task_id` shorter than 1 character or longer than 128 characters, THE SYSTEM SHALL reject it with a validation error.
- **REQ-02:** WHEN `TaskSpec` is instantiated with `depends_on` containing more than 128 elements, THE SYSTEM SHALL reject it with a validation error.
- **REQ-03:** WHEN `TaskSpec` or `ExecutionPlan` receives unexpected fields, THE SYSTEM SHALL reject them (`extra="forbid"`).

### Input & Graph Validation
- **REQ-04:** WHEN `compile_execution_plan` is called with `max_steps` outside the inclusive range `1..1_000_000` (or non-integer/bool), THE SYSTEM SHALL raise `ValueError`.
- **REQ-05:** WHEN `compile_execution_plan` is called with an empty `tasks` tuple, THE SYSTEM SHALL raise `ValueError`.
- **REQ-06:** WHEN `tasks` contains duplicate `task_id` values, THE SYSTEM SHALL raise `ValueError`.
- **REQ-07:** WHEN any `TaskSpec.depends_on` references a `task_id` not present in `tasks`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-08:** WHEN any `TaskSpec.depends_on` references its own `task_id` (self-loop), THE SYSTEM SHALL raise `ValueError`.
- **REQ-09:** WHEN the task dependency graph contains a cycle of length >= 2, THE SYSTEM SHALL raise `ValueError`.

### Bounded Execution & Deterministic Ordering
- **REQ-10:** WHEN loop iterations in graph construction or Kahn's traversal exceed `max_steps`, THE SYSTEM SHALL raise `ValueError`.
- **REQ-11:** WHEN the task graph is a valid DAG, THE SYSTEM SHALL compute `ordered_task_ids` as the unique lexicographically smallest Kahn topological order by repeatedly popping the lexicographically smallest ready `task_id` from a min-heap.
- **REQ-12:** WHEN the task graph has no dependencies, THE SYSTEM SHALL set `layer_count` to `1`.
- **REQ-13:** WHEN the task graph has dependencies, THE SYSTEM SHALL compute `layer_count` iteratively without recursion as `max_t(1 + max_{d in deps(t)} depth(d))` (where tasks with no dependencies have `depth(t) = 1`).

---

## 5. Acceptance Scenarios

#### Scenario: Deterministic lexicographical Kahn ordering on independent and branching tasks
- **GIVEN** `tasks = (TaskSpec(task_id="c", depends_on=("a",)), TaskSpec(task_id="b"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=2)`

#### Scenario: Multi-layer critical-path depth calculation
- **GIVEN** a diamond DAG `a -> b -> d` and `a -> c -> d` plus independent task `e`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("a", "b", "c", "d", "e")` and `layer_count` is `3`

#### Scenario: All independent tasks yield layer_count of 1
- **GIVEN** `tasks = (TaskSpec(task_id="z"), TaskSpec(task_id="m"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("a", "m", "z")` and `layer_count` is `1`

#### Scenario: Empty tasks rejected
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Duplicate task_id rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Unknown dependency ID rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Self-loop rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Cycle rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("a",)))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Execution exceeding max_steps rejected
- **GIVEN** a valid graph with 5 tasks and `max_steps=3`
- **WHEN** `compile_execution_plan(tasks, max_steps=3)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Invalid max_steps bounds rejected
- **GIVEN** `max_steps=0` or `max_steps=1_000_001`
- **WHEN** `compile_execution_plan((TaskSpec(task_id="a"),), max_steps=max_steps)` is called
- **THEN** a `ValueError` is raised

# Specification: `topo_planner`

## Overview

The `topo_planner` package provides deterministic topological execution planning for directed acyclic task graphs in Python 3.14. Given a tuple of `TaskSpec` definitions, it validates graph integrity, enforces bounded execution, computes the unique lexicographically smallest Kahn topological order, and calculates the critical-path node depth (`layer_count`) iteratively without unbounded recursion.

---

## Package & Module Layout

- `src/topo_planner/__init__.py` (optional package exports)
- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

---

## Public API & Data Contracts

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

---

## Persona User Stories

### US-1: Deterministic Task Ordering
As a workflow orchestrator developer, I want to compile a set of `TaskSpec` items into a unique lexicographically smallest topological order, so that execution order is 100% reproducible across runs and environments.

### US-2: Critical-Path Depth Calculation
As a scheduling engine maintainer, I want `ExecutionPlan.layer_count` to report the critical-path node depth of the task graph without recursion, so that I can estimate parallel stage depth safely even on deep chains.

### US-3: Graph & Resource Guardrails
As a platform reliability engineer, I want invalid inputs (empty task lists, duplicate IDs, unknown dependencies, self-loops, cycles, or graphs exceeding `max_steps`) to raise descriptive `ValueError` exceptions, so that malformed or unbounded graphs fail fast before execution.

---

## EARS Requirements

### REQ-1: Input Contract Validation
1. THE SYSTEM SHALL define `TaskSpec(BaseModel)` in `src/topo_planner/contracts.py` with `task_id: str` constrained to length `1..128` and `depends_on: tuple[str, ...] = ()` constrained to length `0..128`, rejecting unexpected fields.
2. THE SYSTEM SHALL define `ExecutionPlan(BaseModel)` in `src/topo_planner/contracts.py` with `ordered_task_ids: tuple[str, ...]` and `layer_count: int`, rejecting unexpected fields.
3. WHEN `max_steps` is outside the inclusive range `1..1_000_000`, THE SYSTEM SHALL raise `ValueError`.
4. WHEN `tasks` is empty (`len(tasks) == 0`), THE SYSTEM SHALL raise `ValueError`.

### REQ-2: Graph Integrity Validation
1. WHEN two or more `TaskSpec` entries share the same `task_id`, THE SYSTEM SHALL raise `ValueError` identifying the duplicate `task_id`.
2. WHEN any `TaskSpec.depends_on` contains a dependency ID not present among the defined `task_id` values, THE SYSTEM SHALL raise `ValueError` identifying the unknown dependency.
3. WHEN any `TaskSpec.depends_on` contains its own `task_id`, THE SYSTEM SHALL raise `ValueError` identifying the self-loop.
4. WHEN the dependency graph contains a cycle of length >= 2, THE SYSTEM SHALL raise `ValueError` indicating a cycle was detected.

### REQ-3: Bounded Execution & Iterative Depth Computation
1. THE SYSTEM SHALL track loop iterations during topological compilation and, WHEN iteration count exceeds `max_steps`, THE SYSTEM SHALL raise `ValueError`.
2. THE SYSTEM SHALL compute `layer_count` iteratively in topological order (`1` when a task has no dependencies, else `1 + max(depth[d] for d in deps(t))`, taking `max` across all tasks) without unbounded recursion.

### REQ-4: Lexicographically Smallest Kahn Ordering
1. WHILE compiling a valid DAG, THE SYSTEM SHALL always select and emit the lexicographically smallest `task_id` among all currently ready tasks (in-degree `0`), using a min-heap priority queue.
2. WHEN a task has duplicate entries in `depends_on` for the same valid upstream `task_id`, THE SYSTEM SHALL deduplicate dependency edges per task before computing in-degrees so in-degree accounting remains exact.

---

## Acceptance Scenarios

#### Scenario: Empty tasks rejected
GIVEN an empty tuple `tasks = ()`
WHEN `compile_execution_plan(tasks)` is called
THEN it raises `ValueError`.

#### Scenario: Invalid max_steps bounds rejected
GIVEN a valid `TaskSpec(task_id="a")`
WHEN `compile_execution_plan((TaskSpec(task_id="a"),), max_steps=0)` or `max_steps=1_000_001` is called
THEN it raises `ValueError`.

#### Scenario: Duplicate task_id rejected
GIVEN `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
WHEN `compile_execution_plan(tasks)` is called
THEN it raises `ValueError`.

#### Scenario: Unknown depends_on ID rejected
GIVEN `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
WHEN `compile_execution_plan(tasks)` is called
THEN it raises `ValueError`.

#### Scenario: Self-loop rejected
GIVEN `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
WHEN `compile_execution_plan(tasks)` is called
THEN it raises `ValueError`.

#### Scenario: Multi-node cycle rejected
GIVEN `tasks = (TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("a",)))`
WHEN `compile_execution_plan(tasks)` is called
THEN it raises `ValueError`.

#### Scenario: Single task with no dependencies
GIVEN `tasks = (TaskSpec(task_id="solo"),)`
WHEN `compile_execution_plan(tasks)` is called
THEN it returns `ExecutionPlan(ordered_task_ids=("solo",), layer_count=1)`.

#### Scenario: Independent tasks emit lexicographical order and layer_count 1
GIVEN `tasks = (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b"))`
WHEN `compile_execution_plan(tasks)` is called
THEN it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)`.

#### Scenario: Diamond DAG produces lexicographically smallest Kahn order and critical-path depth
GIVEN `tasks` where `"d"` depends on `("b", "c")`, `"b"` depends on `("a",)`, `"c"` depends on `("a",)`, and `"a"` has no dependencies
WHEN `compile_execution_plan(tasks)` is called
THEN `ordered_task_ids` is `("a", "b", "c", "d")` and `layer_count` is `3`.

#### Scenario: Step limit exceeded raises ValueError
GIVEN a valid chain of 5 tasks and `max_steps=3`
WHEN `compile_execution_plan(tasks, max_steps=3)` is called
THEN it raises `ValueError`.

#### Scenario: Deep chain succeeds iteratively without recursion limit
GIVEN a linear dependency chain of 1,500 tasks
WHEN `compile_execution_plan(tasks, max_steps=10_000)` is called
THEN it returns `ExecutionPlan` with all 1,500 tasks in order and `layer_count == 1500` without raising `RecursionError`.

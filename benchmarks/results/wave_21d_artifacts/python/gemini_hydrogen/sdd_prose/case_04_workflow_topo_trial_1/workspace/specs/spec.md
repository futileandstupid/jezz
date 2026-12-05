# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a deterministic topological execution planner for directed acyclic task graphs (DAGs). Given a tuple of `TaskSpec` definitions, it validates graph integrity and bounds, computes the unique lexicographically smallest Kahn topological order, and calculates the critical-path node depth (`layer_count`) iteratively without unbounded recursion.

## 2. Target Package & Module Layout

- `src/topo_planner/__init__.py` (optional re-exports)
- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

## 3. Exact Public Signatures & Data Contracts

### 3.1 `src/topo_planner/contracts.py`

Target Python 3.14 with `pydantic.BaseModel` (forbidding unexpected extra fields where appropriate per Article IV).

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

### 3.2 `src/topo_planner/planner.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    ...
```

## 4. Persona User Stories

- **US-1 (Pipeline Orchestrator):** As a build/workflow orchestrator, I want to compile a set of `TaskSpec` items into a deterministic `ExecutionPlan`, so that independent and dependent tasks execute in a reproducible order.
- **US-2 (Platform Engineer):** As a platform engineer, I want invalid task graphs (empty input, duplicate IDs, unknown dependencies, self-loops, cycles) to fail fast with descriptive `ValueError` exceptions, so that misconfigured pipelines are caught before execution.
- **US-3 (Reliability Engineer):** As a reliability engineer, I want execution planning to enforce a strict `max_steps` iteration bound and avoid unbounded recursion, so that large or adversarial graphs cannot exhaust stack space or hang the planner.
- **US-4 (Scheduler Developer):** As a scheduler developer, I want `ExecutionPlan.layer_count` to report the critical-path node depth, so that I know the minimum number of sequential execution waves required.

## 5. EARS Requirements

### 5.1 Contract Validation
- **REQ-1:** WHEN a `TaskSpec` is instantiated with `task_id` shorter than 1 character or longer than 128 characters, THE SYSTEM SHALL reject it with a `ValidationError`.
- **REQ-2:** WHEN a `TaskSpec` is instantiated with `depends_on` containing more than 128 entries, THE SYSTEM SHALL reject it with a `ValidationError`.
- **REQ-3:** WHEN `TaskSpec` or `ExecutionPlan` receives unexpected extra fields, THE SYSTEM SHALL reject them (`extra="forbid"`).

### 5.2 Input & Graph Integrity Validation
- **REQ-4:** WHEN `compile_execution_plan` is called with `max_steps` less than 1 or greater than 1,000,000, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-5:** WHEN `compile_execution_plan` is called with an empty `tasks` tuple (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-6:** WHEN `tasks` contains two or more `TaskSpec` entries with the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-7:** WHEN any `TaskSpec.depends_on` references a `task_id` not present in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-8:** WHEN any `TaskSpec.depends_on` contains its own `task_id` (self-loop), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-9:** WHEN the dependency graph contains a cycle of length >= 2, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 5.3 Deterministic Kahn Ordering & Critical-Path Depth
- **REQ-10:** WHEN `tasks` forms a valid DAG within `max_steps`, THE SYSTEM SHALL emit `ordered_task_ids` as the unique lexicographically smallest Kahn topological order by always popping the lexicographically smallest ready `task_id` (e.g., via a min-heap).
- **REQ-11:** WHEN a `TaskSpec` lists duplicate entries in `depends_on` for the same valid upstream `task_id`, THE SYSTEM SHALL treat the dependency edge as deduplicated for in-degree and topological scheduling without undercounting or stalling.
- **REQ-12:** WHEN `tasks` has no dependency edges, THE SYSTEM SHALL set `layer_count` to `1`.
- **REQ-13:** WHEN `tasks` has dependency edges, THE SYSTEM SHALL compute each node's depth iteratively in topological order as `depth(t) = 1` if `deps(t)` is empty else `1 + max(depth(d) for d in deps(t))`, and set `layer_count = max(depth(t) for t in tasks)` without recursion.

### 5.4 Bounded Execution
- **REQ-14:** WHEN the planner's loop iteration count exceeds `max_steps`, THE SYSTEM SHALL abort immediately and raise a descriptive `ValueError`.

## 6. Acceptance Scenarios

#### Scenario: Single task with no dependencies
- GIVEN a single `TaskSpec(task_id="build")`
- WHEN `compile_execution_plan((TaskSpec(task_id="build"),))` is called
- THEN it returns `ExecutionPlan(ordered_task_ids=("build",), layer_count=1)`

#### Scenario: Lexicographically smallest Kahn topological tie-breaking
- GIVEN tasks `c` (no deps), `a` (no deps), `b` (depends on `c`), and `d` (depends on `a` and `b`)
- WHEN `compile_execution_plan` is called
- THEN `a` and `c` are initially ready, `a` is popped first, then `c` (unlocking `b`), then `b` (unlocking `d`), then `d`, yielding `ordered_task_ids=("a", "c", "b", "d")` and `layer_count=3`

#### Scenario: Diamond DAG critical-path depth
- GIVEN `start` (no deps), `left` (depends on `start`), `right` (depends on `left`), and `join` (depends on `start` and `right`)
- WHEN `compile_execution_plan` is called
- THEN `ordered_task_ids=("start", "left", "right", "join")` and `layer_count=4`

#### Scenario: Duplicate dependency IDs within a single TaskSpec
- GIVEN `a` (no deps) and `b` with `depends_on=("a", "a")`
- WHEN `compile_execution_plan` is called
- THEN `b` is scheduled once `a` completes, returning `ordered_task_ids=("a", "b")` and `layer_count=2`

#### Scenario: Empty tasks rejected
- GIVEN `tasks = ()`
- WHEN `compile_execution_plan(tasks)` is called
- THEN a `ValueError` is raised

#### Scenario: Duplicate task_id rejected
- GIVEN `(TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- WHEN `compile_execution_plan` is called
- THEN a `ValueError` is raised

#### Scenario: Unknown dependency rejected
- GIVEN `(TaskSpec(task_id="a", depends_on=("missing",)),)`
- WHEN `compile_execution_plan` is called
- THEN a `ValueError` is raised

#### Scenario: Self-loop rejected
- GIVEN `(TaskSpec(task_id="a", depends_on=("a",)),)`
- WHEN `compile_execution_plan` is called
- THEN a `ValueError` is raised

#### Scenario: Multi-node cycle rejected
- GIVEN `a` depending on `b` and `b` depending on `a`
- WHEN `compile_execution_plan` is called
- THEN a `ValueError` is raised

#### Scenario: Out-of-range max_steps rejected
- GIVEN a valid `tasks` tuple and `max_steps=0` or `max_steps=1_000_001`
- WHEN `compile_execution_plan(tasks, max_steps=max_steps)` is called
- THEN a `ValueError` is raised

#### Scenario: Execution exceeding max_steps rejected
- GIVEN a valid DAG with 5 tasks and `max_steps=3`
- WHEN `compile_execution_plan(tasks, max_steps=3)` is called
- THEN a `ValueError` is raised because loop iterations exceed `max_steps`

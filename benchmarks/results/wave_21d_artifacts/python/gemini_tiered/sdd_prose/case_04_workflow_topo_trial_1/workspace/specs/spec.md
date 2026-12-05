# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a deterministic, bounded topological execution planner for directed acyclic task graphs (DAGs) targeting Python 3.14. Given a sequence of `TaskSpec` definitions declaring task identifiers and prerequisite dependencies, it validates graph integrity, enforces a strict step budget to prevent unbounded execution, computes the unique lexicographically smallest Kahn topological ordering, and calculates the critical-path node depth (`layer_count`) iteratively without recursion.

## 2. Package Layout & Exact Public API

### 2.1 Package Paths
- `src/topo_planner/__init__.py` (package exports)
- `src/topo_planner/contracts.py` (Pydantic v2 data models)
- `src/topo_planner/planner.py` (deterministic Kahn planner & critical-path depth computation)
- `tests/test_topo_planner.py` (`pytest` unit test suite)

### 2.2 Public Data Contracts (`src/topo_planner/contracts.py`)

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

### 2.3 Public Planner Signature (`src/topo_planner/planner.py`)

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

1. **As a** workflow orchestration engineer, **I want** to submit a tuple of `TaskSpec` models to `compile_execution_plan` and receive a deterministic, lexicographically smallest topological execution order, **so that** identical task graphs always produce identical execution plans across runs and environments.
2. **As a** build-system maintainer, **I want** the planner to compute the critical-path node depth (`layer_count`) iteratively without recursion, **so that** I can gauge the minimum parallel execution waves required even for deep dependency chains without risking `RecursionError`.
3. **As a** platform reliability engineer, **I want** the planner to reject malformed schemas, empty task sets, duplicate task IDs, unknown dependencies, self-loops, cycles, and excessive iteration counts with descriptive `ValueError` exceptions, **so that** invalid or pathological graphs fail fast and safely.

## 4. EARS Requirements

### 4.1 Data Modeling & Schema Containment
- **REQ-001**: WHEN a `TaskSpec` is instantiated, THE SYSTEM SHALL validate that `task_id` is a `str` with length in `1..128` and `depends_on` is a `tuple[str, ...]` (defaulting to `()`) with length in `0..128`.
- **REQ-002**: WHEN a `TaskSpec` or `ExecutionPlan` is instantiated with unexpected extra fields, THE SYSTEM SHALL reject the input via Pydantic validation (`extra="forbid"`).
- **REQ-003**: WHEN an `ExecutionPlan` is produced, THE SYSTEM SHALL represent `ordered_task_ids` as `tuple[str, ...]` and `layer_count` as an `int` greater than or equal to `1`.

### 4.2 Input Validation & Bounded Execution
- **REQ-004**: WHEN `compile_execution_plan` is called with `max_steps` outside the inclusive range `1..1_000_000` (or a `bool` value), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-005**: WHEN `compile_execution_plan` is called with an empty `tasks` tuple, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-006**: WHEN `tasks` contains two or more `TaskSpec` instances sharing the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the duplicate `task_id`.
- **REQ-007**: WHEN any `TaskSpec` lists its own `task_id` inside `depends_on`, THE SYSTEM SHALL raise a descriptive `ValueError` indicating a self-loop.
- **REQ-008**: WHEN any `TaskSpec` lists a dependency ID in `depends_on` that does not match any `task_id` in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the unknown dependency ID.
- **REQ-009**: WHEN the dependency graph contains any directed cycle (including cycles within a disconnected subgraph), THE SYSTEM SHALL raise a descriptive `ValueError` indicating a dependency cycle.
- **REQ-010**: WHILE constructing the graph, traversing ready nodes, and relaxing outgoing edges, THE SYSTEM SHALL count loop iterations against `max_steps`, and WHEN the iteration count exceeds `max_steps`, THE SYSTEM SHALL immediately abort and raise a descriptive `ValueError`.

### 4.3 Deterministic Kahn Ordering & Critical-Path Depth
- **REQ-011**: WHEN all inputs are valid and acyclic within `max_steps`, THE SYSTEM SHALL compute the unique lexicographically smallest Kahn topological order by maintaining a min-heap of ready (zero in-degree) `task_id`s and always popping the lexicographically smallest ready `task_id`.
- **REQ-012**: WHEN a `TaskSpec` lists the same valid dependency ID multiple times in `depends_on`, THE SYSTEM SHALL deduplicate prerequisite edges per task so each unique prerequisite contributes once to in-degree and edge relaxation.
- **REQ-013**: WHEN computing `layer_count`, THE SYSTEM SHALL evaluate each task's critical-path node depth iteratively in topological order without recursion, setting `depth(t) = 1` when `deps(t)` is empty and `depth(t) = 1 + max_{d in deps(t)} depth(d)` otherwise, and returning `layer_count = max_t depth(t)` (which equals `1` when no dependencies exist).

## 5. Acceptance Scenarios

#### Scenario: Independent tasks with no dependencies
- **GIVEN** `tasks = (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)`.

#### Scenario: Diamond DAG with lexicographically smallest tie-breaking and critical-path depth
- **GIVEN** `tasks` where `"d"` depends on `("b", "c")`, `"b"` depends on `("a",)`, `"c"` depends on `("a",)`, and `"a"` has no dependencies
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("a", "b", "c", "d")` and `layer_count` is `3`.

#### Scenario: Lexicographical tie-breaking across multiple ready frontiers
- **GIVEN** `tasks` where `"b"` depends on `("z",)`, `"a"` has no dependencies, `"z"` has no dependencies, and `"m"` depends on `("a",)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `"a"` is popped first (ready set `{a, z}`), unlocking `"m"` (ready set `{m, z}`), then `"m"` is popped before `"z"`, then `"z"` unlocks `"b"`, yielding `ordered_task_ids == ("a", "m", "z", "b")` and `layer_count == 2`.

#### Scenario: Duplicate prerequisite references within a single task
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="b", depends_on=("a", "a")))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** duplicate edge `a -> b` is deduplicated and the planner returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`.

#### Scenario: Deep linear chain without recursion
- **GIVEN** a linear chain of 2,000 tasks `t_0000 -> t_0001 -> ... -> t_1999` exceeding Python's default recursion limit
- **WHEN** `compile_execution_plan(tasks, max_steps=100_000)` is called
- **THEN** it succeeds without `RecursionError`, returning all 2,000 tasks in dependency order with `layer_count == 2000`.

#### Scenario: Empty tasks tuple rejected
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` indicating that `tasks` must not be empty.

#### Scenario: Duplicate task IDs rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` identifying duplicate task ID `"a"`.

#### Scenario: Self-loop rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` indicating a self-loop on `"a"`.

#### Scenario: Unknown dependency ID rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` identifying unknown dependency `"missing"`.

#### Scenario: Multi-node cycle rejected
- **GIVEN** `tasks` where `"a"` depends on `("b",)`, `"b"` depends on `("c",)`, and `"c"` depends on `("a",)` (optionally alongside an acyclic task `"root"`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` indicating a dependency cycle.

#### Scenario: Invalid `max_steps` bounds rejected
- **GIVEN** valid `tasks = (TaskSpec(task_id="a"),)`
- **WHEN** `compile_execution_plan(tasks, max_steps=0)` or `compile_execution_plan(tasks, max_steps=1_000_001)` is called
- **THEN** it raises `ValueError` indicating `max_steps` must be between `1` and `1_000_000`.

#### Scenario: Execution exceeding `max_steps` aborted
- **GIVEN** a valid graph requiring more loop iterations than `max_steps=2` (e.g., 5 tasks)
- **WHEN** `compile_execution_plan(tasks, max_steps=2)` is called
- **THEN** it raises `ValueError` indicating that execution exceeded `max_steps`.

#### Scenario: Pydantic schema constraints on `TaskSpec`
- **GIVEN** `task_id=""` or `len(task_id) == 129` or `len(depends_on) == 129` or an unexpected keyword argument `extra_field=1`
- **WHEN** `TaskSpec(...)` is instantiated
- **THEN** Pydantic raises `ValidationError`.

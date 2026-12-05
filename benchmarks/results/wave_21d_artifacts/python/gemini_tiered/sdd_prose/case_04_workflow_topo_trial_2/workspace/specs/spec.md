# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a deterministic, bounded topological task planner for Python 3.14. Given a collection of task specifications with directed dependencies, it validates the dependency graph, computes the unique lexicographically smallest Kahn topological execution order, and calculates the critical-path node depth (`layer_count`) iteratively without recursion.

## 2. Package Layout & Public API Signatures

### 2.1 Package Paths
- `src/topo_planner/__init__.py`
- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

### 2.2 Public Contracts (`src/topo_planner/contracts.py`)

```python
from pydantic import BaseModel, ConfigDict, Field

class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(..., min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)

class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(..., ge=1)
```

### 2.3 Public Planner Function (`src/topo_planner/planner.py`)

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan: ...
```

## 3. Persona User Stories

### Story 1: Deterministic Build & Workflow Scheduling
**As a** workflow orchestration engineer,  
**I want** `compile_execution_plan` to validate a DAG of `TaskSpec` records and emit the unique lexicographically smallest topological execution order,  
**so that** identical dependency graphs always produce reproducible, deterministic execution schedules regardless of input ordering.

### Story 2: Critical-Path Depth Estimation
**As a** pipeline capacity planner,  
**I want** `ExecutionPlan.layer_count` to report the exact critical-path node depth of the dependency graph,  
**so that** I can determine the minimum number of sequential execution waves required when independent tasks run in parallel.

### Story 3: Defensive Validation & Bounded Execution
**As a** platform reliability engineer,  
**I want** `topo_planner` to reject malformed contracts, invalid dependency graphs (empty inputs, duplicates, missing dependencies, self-loops, cycles), and executions that exceed `max_steps` without using recursion,  
**so that** untrusted or pathological task graphs fail fast with descriptive `ValueError` diagnostics and never cause stack overflows or unbounded CPU loops.

## 4. EARS Requirements

### 4.1 Data Contracts (`src/topo_planner/contracts.py`)
- **REQ-001**: THE SYSTEM SHALL define `TaskSpec(BaseModel)` with fields `task_id: str` (length 1 to 128 inclusive) and `depends_on: tuple[str, ...] = ()` (length 0 to 128 inclusive).
- **REQ-002**: WHEN `TaskSpec` is instantiated with a `task_id` shorter than 1 character or longer than 128 characters, THE SYSTEM SHALL reject instantiation with a Pydantic `ValidationError`.
- **REQ-003**: WHEN `TaskSpec` is instantiated with more than 128 entries in `depends_on`, THE SYSTEM SHALL reject instantiation with a Pydantic `ValidationError`.
- **REQ-004**: WHEN `TaskSpec` or `ExecutionPlan` receives unexpected extra fields, THE SYSTEM SHALL reject instantiation with a Pydantic `ValidationError` (`extra="forbid"`).
- **REQ-005**: THE SYSTEM SHALL define `ExecutionPlan(BaseModel)` with fields `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (greater than or equal to 1).

### 4.2 Input & Parameter Validation (`src/topo_planner/planner.py`)
- **REQ-006**: WHEN `compile_execution_plan` is called with `max_steps` less than 1, greater than 1,000,000, or not an integer (including `bool`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-007**: WHEN `compile_execution_plan` is called with an empty `tasks` tuple, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-008**: WHEN `tasks` contains two or more `TaskSpec` entries with the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-009**: WHEN any `TaskSpec.depends_on` contains a `task_id` that does not exist among the provided `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-010**: WHEN any `TaskSpec` lists its own `task_id` in `depends_on` (a self-loop), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-011**: WHEN `tasks` contains a directed dependency cycle of length 2 or more, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-012**: WHEN a `TaskSpec.depends_on` lists the same dependency `task_id` multiple times, THE SYSTEM SHALL deduplicate the dependency edge for in-degree and critical-path calculations so the task becomes ready once that dependency completes.

### 4.3 Topological Ordering, Critical-Path Depth & Bounded Execution
- **REQ-013**: WHEN `tasks` forms a valid DAG, THE SYSTEM SHALL compute the unique lexicographically smallest Kahn topological order by maintaining a min-heap of ready `task_id`s (in-degree 0) and always popping the lexicographically smallest ready `task_id`.
- **REQ-014**: WHEN no task in `tasks` has any dependencies, THE SYSTEM SHALL set `ExecutionPlan.layer_count` to `1`.
- **REQ-015**: WHEN one or more tasks have dependencies, THE SYSTEM SHALL compute each task's depth iteratively in topological order as `depth(t) = 1` if `deps(t)` is empty else `1 + max_{d in deps(t)} depth(d)`, and set `ExecutionPlan.layer_count = max_t depth(t)` without using recursion.
- **REQ-016**: THE SYSTEM SHALL track loop iterations across graph construction and Kahn traversal and, WHEN total counted iterations exceed `max_steps`, THE SYSTEM SHALL abort immediately and raise a descriptive `ValueError`.

## 5. Acceptance Scenarios

#### Scenario: Independent tasks emit lexicographical order with layer_count 1
- **GIVEN** `tasks = (TaskSpec(task_id="c"), TaskSpec(task_id="a"), TaskSpec(task_id="b"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c"), layer_count=1)`

#### Scenario: Diamond DAG computes unique lexicographically smallest Kahn order and critical-path depth
- **GIVEN** tasks `d` (depends on `b`, `c`), `c` (depends on `a`), `b` (depends on `a`), and `a` (no dependencies)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("a", "b", "c", "d")` and `layer_count` is `3`

#### Scenario: Asymmetric branches tie-break lexicographically among all currently ready tasks
- **GIVEN** tasks `z` (no deps), `a` (depends on `z`), `b` (no deps)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** initially ready tasks are `b` and `z`; `b` is popped first, then `z`, which unlocks `a`; `ordered_task_ids` is `("b", "z", "a")` and `layer_count` is `2`

#### Scenario: Longer chain determines critical-path layer_count
- **GIVEN** tasks `t1` (no deps), `t2` (depends on `t1`), `t3` (depends on `t2`), `t4` (depends on `t1`, `t3`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("t1", "t2", "t3", "t4")` and `layer_count` is `4`

#### Scenario: Duplicate dependencies within a single TaskSpec are handled cleanly
- **GIVEN** tasks `a` (no deps) and `b` (depends on `("a", "a")`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("a", "b")` and `layer_count` is `2`

#### Scenario: Empty tasks input is rejected
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Duplicate task_id is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Unknown dependency task_id is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Self-loop dependency is rejected
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Multi-node cycle is rejected
- **GIVEN** tasks `a` (depends on `b`) and `b` (depends on `a`), plus an acyclic task `c` (no deps)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Out-of-range max_steps is rejected
- **GIVEN** a valid `tasks` tuple and `max_steps=0`, `max_steps=-5`, `max_steps=1_000_001`, or `max_steps=True`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Execution exceeding max_steps is rejected
- **GIVEN** a valid chain of 10 tasks and `max_steps=3`
- **WHEN** `compile_execution_plan(tasks, max_steps=3)` is called
- **THEN** a `ValueError` is raised before completing traversal

#### Scenario: Deep linear chain executes iteratively without recursion overflow
- **GIVEN** a valid linear chain of 2,500 tasks (exceeding Python's default recursion limit of 1,000) and sufficient `max_steps`
- **WHEN** `compile_execution_plan(tasks, max_steps=100_000)` is called
- **THEN** it completes without `RecursionError` and returns `layer_count == 2500`

#### Scenario: Contract field constraints and extra fields are enforced
- **GIVEN** invalid `TaskSpec` inputs (`task_id=""`, `task_id="x" * 129`, `depends_on=tuple(str(i) for i in range(129))`, or extra unexpected keyword argument `foo="bar"`)
- **WHEN** `TaskSpec(...)` is instantiated
- **THEN** a Pydantic `ValidationError` is raised

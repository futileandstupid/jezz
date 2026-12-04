# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a Python 3.14 package that validates directed acyclic task dependency graphs and compiles deterministic, bounded execution plans. Given a tuple of `TaskSpec` definitions, `compile_execution_plan` produces an `ExecutionPlan` containing the unique lexicographically smallest Kahn topological ordering and the critical-path node depth (`layer_count`) without unbounded recursion.

## 2. Package Layout & Exact Public Signatures

- Package: `topo_planner`
- Modules:
  - `src/topo_planner/contracts.py`
  - `src/topo_planner/planner.py`
  - `tests/test_topo_planner.py`

### 2.1 `src/topo_planner/contracts.py`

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

### 2.2 `src/topo_planner/planner.py`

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

### US-1: Deterministic Topological Task Ordering
As a workflow orchestrator, I want `compile_execution_plan` to return the unique lexicographically smallest Kahn topological order for a valid task DAG, so that independent tasks execute in a reproducible order across runs and environments.

### US-2: Critical-Path Depth Calculation
As a capacity and latency planner, I want the compiled `ExecutionPlan` to report the critical-path node depth (`layer_count`), so that I know the minimum number of sequential execution waves required to complete all tasks.

### US-3: Strict Contract & Graph Validation
As a platform engineer, I want invalid `TaskSpec` payloads, empty task sets, duplicate task IDs, unknown dependencies, self-loops, and dependency cycles to fail fast with descriptive `ValueError` exceptions, so that malformed graphs never enter execution.

### US-4: Bounded Execution Guardrails
As a reliability engineer, I want `compile_execution_plan` to enforce `max_steps` in `1..1_000_000` and compute `layer_count` iteratively without unbounded recursion, so that large or adversarial graphs cannot exhaust the call stack or run unboundedly.

## 4. Requirements (EARS)

### 4.1 Data Contracts (`contracts.py`)
- **REQ-1:** WHEN a `TaskSpec` is instantiated, THE SYSTEM SHALL require `task_id` to be a `str` with length in `1..128` and `depends_on` to default to `()` with length in `0..128`.
- **REQ-2:** WHEN a `TaskSpec` or `ExecutionPlan` receives unexpected or malformed fields, THE SYSTEM SHALL reject the input via Pydantic validation (`extra="forbid"`).
- **REQ-3:** WHEN an `ExecutionPlan` is instantiated, THE SYSTEM SHALL store `ordered_task_ids: tuple[str, ...]` and `layer_count: int`.

### 4.2 Input & Graph Validation (`planner.py`)
- **REQ-4:** WHEN `compile_execution_plan` is called with `max_steps < 1` or `max_steps > 1_000_000`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-5:** WHEN `compile_execution_plan` is called with an empty `tasks` tuple (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-6:** WHEN `tasks` contains duplicate `task_id` values, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the duplicate `task_id`.
- **REQ-7:** WHEN any `TaskSpec.depends_on` references a `task_id` not present in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the unknown dependency.
- **REQ-8:** WHEN any `TaskSpec.depends_on` contains its own `task_id` (a self-loop), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-9:** WHEN the dependency graph contains a cycle of two or more tasks, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Bounded Execution & Planning Algorithm (`planner.py`)
- **REQ-10:** WHEN the dependency graph is a valid DAG, THE SYSTEM SHALL execute Kahn's algorithm using a min-heap so that at every step the lexicographically smallest ready `task_id` is popped next.
- **REQ-11:** WHEN a `TaskSpec.depends_on` contains duplicate references to the same valid upstream `task_id`, THE SYSTEM SHALL deduplicate edges so in-degree counting and topological ordering remain accurate.
- **REQ-12:** WHEN loop iterations during graph compilation exceed `max_steps`, THE SYSTEM SHALL terminate immediately and raise a descriptive `ValueError`.
- **REQ-13:** WHEN computing `layer_count`, THE SYSTEM SHALL compute critical-path node depth iteratively in topological order (`1` when `depends_on` is empty, else `1 + max(depth[d] for d in depends_on)`) without recursion, returning `max(depth.values())`.

## 5. Acceptance Scenarios

#### Scenario: Empty tasks rejected
- **GIVEN** an empty tuple `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Invalid max_steps rejected
- **GIVEN** a valid `tasks` tuple and `max_steps = 0` or `max_steps = 1_000_001`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Duplicate task_id rejected
- **GIVEN** `tasks` containing two `TaskSpec` instances with `task_id="a"`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Unknown dependency rejected
- **GIVEN** `TaskSpec(task_id="a", depends_on=("missing",))`
- **WHEN** `compile_execution_plan((TaskSpec(task_id="a", depends_on=("missing",)),))` is called
- **THEN** a `ValueError` is raised

#### Scenario: Self-loop rejected
- **GIVEN** `TaskSpec(task_id="a", depends_on=("a",))`
- **WHEN** `compile_execution_plan((TaskSpec(task_id="a", depends_on=("a",)),))` is called
- **THEN** a `ValueError` is raised

#### Scenario: Multi-node cycle rejected
- **GIVEN** `TaskSpec(task_id="a", depends_on=("b",))` and `TaskSpec(task_id="b", depends_on=("a",))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Execution exceeding max_steps rejected
- **GIVEN** a valid DAG requiring more than `max_steps` loop iterations (e.g., 5 tasks with `max_steps=3`)
- **WHEN** `compile_execution_plan(tasks, max_steps=3)` is called
- **THEN** a `ValueError` is raised

#### Scenario: Lexicographically smallest Kahn topological order
- **GIVEN** independent tasks `"c"`, `"a"`, `"b"` and dependent task `"d"` depending on `"b"`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ExecutionPlan.ordered_task_ids` is `("a", "b", "c", "d")` (always popping the lexicographically smallest ready `task_id`)

#### Scenario: Critical-path layer_count with no dependencies
- **GIVEN** tasks `"x"` and `"y"` with empty `depends_on`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ExecutionPlan.layer_count` is `1`

#### Scenario: Critical-path layer_count on diamond DAG
- **GIVEN** `"root"` (no deps), `"left"` (depends on `"root"`), `"mid"` (depends on `"left"`), `"right"` (depends on `"root"`), and `"sink"` (depends on `"mid"`, `"right"`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ExecutionPlan.layer_count` is `4` (`root` -> `left` -> `mid` -> `sink`)

#### Scenario: Contract field bounds enforced
- **GIVEN** `task_id=""` or `len(task_id) == 129` or `len(depends_on) == 129` or an unexpected extra field
- **WHEN** `TaskSpec(...)` is constructed
- **THEN** a Pydantic `ValidationError` is raised

## 6. Verification Plan (`tests/test_topo_planner.py`)

- Unit tests in `tests/test_topo_planner.py` executed via `pytest` covering:
  - `TaskSpec` and `ExecutionPlan` boundary validation (`task_id` 1..128, `depends_on` 0..128, `extra="forbid"`)
  - Empty `tasks`, duplicate `task_id`, unknown `depends_on`, self-loop, and multi-node cycle rejection (`ValueError`)
  - `max_steps` bounds (`< 1`, `> 1_000_000`) and loop-iteration budget exhaustion (`ValueError`)
  - Lexicographically smallest Kahn ordering on branching/fork-join DAGs
  - `layer_count == 1` when no dependencies exist and exact critical-path depth on asymmetric/diamond DAGs
  - Deep linear chain exceeding default Python recursion limit (e.g., 2,000 nodes) completing without `RecursionError`

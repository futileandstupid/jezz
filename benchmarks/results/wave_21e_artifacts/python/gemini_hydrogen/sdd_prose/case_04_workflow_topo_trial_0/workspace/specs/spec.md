# Specification: topo_planner

## 1. Overview

The `topo_planner` package provides deterministic topological execution planning for directed acyclic task graphs (DAGs). Given a collection of task specifications with explicit dependency edges, it validates graph integrity, enforces bounded iteration limits, computes the unique lexicographically smallest topological ordering via Kahn's algorithm, and calculates the critical-path node depth (`layer_count`) iteratively without unbounded recursion.

## 2. Target Layout & Public API Signatures

### 2.1 Package Structure

- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

### 2.2 Public Contracts (`src/topo_planner/contracts.py`)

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

### 2.3 Public Planner Function (`src/topo_planner/planner.py`)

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

1. **Deterministic Build Orchestration**
   As a workflow orchestrator engineer, I want `compile_execution_plan` to always produce the unique lexicographically smallest Kahn topological order, so that identical task graphs yield reproducible execution sequences across runs and environments.

2. **Critical-Path Parallelism Sizing**
   As a pipeline scheduler, I want `ExecutionPlan.layer_count` to report the exact critical-path node depth, so that I know the minimum number of sequential execution stages required to complete the workflow.

3. **Strict Graph & Resource Guardrails**
   As a platform reliability engineer, I want invalid task graphs (empty inputs, duplicate IDs, unknown dependencies, self-loops, cycles) and excessive iteration counts (`max_steps`) to be rejected with descriptive `ValueError` exceptions, so that malformed graphs fail fast without hanging or overflowing the call stack.

## 4. EARS Requirements

### 4.1 Data Contracts & Validation

- **REQ-1 (TaskSpec Constraints):** WHEN constructing a `TaskSpec` instance, THE SYSTEM SHALL enforce `task_id` as a `str` with length in `1..128`, enforce `depends_on` as a `tuple[str, ...]` defaulting to `()` with length in `0..128`, and reject unexpected extra fields.
- **REQ-2 (ExecutionPlan Constraints):** WHEN constructing an `ExecutionPlan` instance, THE SYSTEM SHALL store `ordered_task_ids` as `tuple[str, ...]` and `layer_count` as an `int` greater than or equal to `1`, and reject unexpected extra fields.
- **REQ-3 (max_steps Bounds):** WHEN `compile_execution_plan` is called with `max_steps` outside the inclusive range `1..1_000_000` (or non-integer/boolean), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-4 (Empty Task Tuple):** WHEN `compile_execution_plan` is called with an empty `tasks` tuple (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.2 Graph Integrity Validation

- **REQ-5 (Duplicate Task IDs):** WHEN `tasks` contains two or more `TaskSpec` entries with the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-6 (Self-Loop Rejection):** WHEN any `TaskSpec` lists its own `task_id` inside `depends_on`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-7 (Unknown Dependency Rejection):** WHEN any `TaskSpec` lists a dependency ID in `depends_on` that does not match any `task_id` in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-8 (Cycle Rejection):** WHEN the dependency graph defined by `tasks` contains one or more cycles, THE SYSTEM SHALL raise a descriptive `ValueError`.

### 4.3 Topological Ordering & Depth Calculation

- **REQ-9 (Lexicographically Smallest Kahn Order):** WHEN `tasks` forms a valid DAG within `max_steps`, THE SYSTEM SHALL compute `ordered_task_ids` using Kahn's algorithm with a min-heap (or equivalent priority structure) that always pops the lexicographically smallest ready `task_id`.
- **REQ-10 (Duplicate Dependency Entries Within a Task):** WHEN a `TaskSpec` lists the same valid dependency ID multiple times in `depends_on`, THE SYSTEM SHALL deduplicate dependency edges per task so in-degrees and Kahn readiness are counted accurately.
- **REQ-11 (Critical-Path Node Depth):** WHEN `tasks` forms a valid DAG, THE SYSTEM SHALL compute `layer_count` iteratively in topological order without unbounded recursion, where `depth(t) = 1` if `deps(t)` is empty and `depth(t) = 1 + max_{d in deps(t)} depth(d)` otherwise, and `layer_count = max_t depth(t)`.
- **REQ-12 (Bounded Execution):** WHEN loop iterations during graph construction, Kahn traversal, or depth computation exceed `max_steps`, THE SYSTEM SHALL abort immediately and raise a descriptive `ValueError`.

## 5. Acceptance Scenarios

#### Scenario: Linear chain produces exact topological order and depth
- **GIVEN** tasks `C` (depends on `B`), `B` (depends on `A`), and `A` (no dependencies) provided in reverse order
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("A", "B", "C"), layer_count=3)`.

#### Scenario: Diamond DAG selects lexicographically smallest ready task and critical-path depth
- **GIVEN** tasks `start` (no deps), `branch_z` (depends on `start`), `branch_a` (depends on `start`), and `end` (depends on `branch_z`, `branch_a`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("start", "branch_a", "branch_z", "end")` and `layer_count` is `3`.

#### Scenario: Disconnected independent tasks produce layer_count of 1
- **GIVEN** tasks `delta`, `alpha`, `charlie` with empty `depends_on` tuples
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("alpha", "charlie", "delta")` and `layer_count` is `1`.

#### Scenario: Deep chain succeeds without recursion limit errors
- **GIVEN** a valid linear chain of 2,000 tasks (exceeding Python's default recursion limit of 1,000)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it completes iteratively without `RecursionError` and returns `layer_count == 2000`.

#### Scenario: Empty tasks input is rejected
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised indicating `tasks` must not be empty.

#### Scenario: Duplicate task_id is rejected
- **GIVEN** two `TaskSpec` items sharing `task_id="build"`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised identifying the duplicate `task_id`.

#### Scenario: Unknown dependency ID is rejected
- **GIVEN** a `TaskSpec` with `task_id="deploy"` and `depends_on=("missing_task",)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised identifying the unknown dependency.

#### Scenario: Self-loop dependency is rejected
- **GIVEN** a `TaskSpec` with `task_id="lint"` and `depends_on=("lint",)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised identifying the self-loop.

#### Scenario: Multi-node cycle is rejected
- **GIVEN** tasks `A` (depends on `B`) and `B` (depends on `A`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** a `ValueError` is raised indicating a cycle was detected.

#### Scenario: Out-of-range max_steps is rejected
- **GIVEN** `max_steps=0` or `max_steps=1_000_001`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** a `ValueError` is raised indicating `max_steps` must be between `1` and `1_000_000`.

#### Scenario: Execution exceeding max_steps is rejected
- **GIVEN** a valid 10-task DAG and `max_steps=3`
- **WHEN** `compile_execution_plan(tasks, max_steps=3)` is called
- **THEN** a `ValueError` is raised indicating execution exceeded `max_steps`.

#### Scenario: TaskSpec field validation rejects invalid lengths and extra fields
- **GIVEN** `TaskSpec(task_id="")`, `TaskSpec(task_id="x" * 129)`, `TaskSpec(task_id="ok", depends_on=("d",) * 129)`, or `TaskSpec(task_id="ok", unknown=1)`
- **WHEN** constructing `TaskSpec`
- **THEN** Pydantic `ValidationError` is raised.

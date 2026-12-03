# Specification: `topo_planner`

## 1. Overview

`topo_planner` is a Python 3.14 package that compiles a collection of interdependent tasks into a deterministic, cycle-free execution plan. Given a tuple of `TaskSpec` definitions, the planner validates graph integrity, enforces bounded iterative execution (`max_steps`), and produces an `ExecutionPlan` containing:

1. The unique **lexicographically smallest** topological ordering produced by Kahn's algorithm (always selecting the lexicographically smallest ready `task_id`).
2. The **critical-path node depth** (`layer_count`), computed iteratively without recursion.

---

## 2. Public Package Layout & Exact Signatures

Target runtime: **Python 3.14** with explicit type annotations and Pydantic v2 models (`pydantic.BaseModel`).

### 2.1 Package & File Structure

- `src/topo_planner/__init__.py` — Re-exports `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan`.
- `src/topo_planner/contracts.py` — Data contracts (`TaskSpec`, `ExecutionPlan`).
- `src/topo_planner/planner.py` — Topological compilation engine (`compile_execution_plan`).
- `tests/test_topo_planner.py` — `pytest` unit test suite.

### 2.2 Data Contracts (`src/topo_planner/contracts.py`)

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

### 2.3 Planner Function (`src/topo_planner/planner.py`)

```python
def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    ...
```

- `tasks`: Non-empty `tuple[TaskSpec, ...]`.
- `max_steps`: Keyword-only `int` (rejecting `bool`), bounded to `1 <= max_steps <= 1_000_000`, defaulting to `10_000`.
- Returns: `ExecutionPlan` with `ordered_task_ids: tuple[str, ...]` and `layer_count: int`.
- Raises: `ValueError` for all domain, graph-integrity, bound, and step-budget violations.

---

## 3. Persona User Stories

### US-1: Deterministic Task Ordering
**As a** workflow orchestration engineer,
**I want** `compile_execution_plan` to return the unique lexicographically smallest Kahn topological order,
**so that** execution schedules are 100% reproducible across runs regardless of input task order.

### US-2: Critical-Path Depth Calculation
**As a** pipeline capacity planner,
**I want** `ExecutionPlan.layer_count` to report the exact critical-path node depth (1 when no dependencies exist, otherwise `max_t(1 + max_{d in deps(t)} depth(d))`),
**so that** I can determine the minimum number of sequential execution waves required under unbounded parallelism.

### US-3: Strict Contract & Input Validation
**As a** platform security engineer,
**I want** `TaskSpec` and `ExecutionPlan` to enforce length bounds and reject unexpected fields, and `compile_execution_plan` to reject empty inputs, duplicate task IDs, unknown dependencies, self-loops, and cycles with descriptive `ValueError` exceptions,
**so that** malformed or inconsistent task graphs fail fast and never corrupt downstream schedulers.

### US-4: Bounded Non-Recursive Execution
**As a** reliability engineer,
**I want** graph compilation and depth calculation to run iteratively without recursion and abort with `ValueError` if loop iterations exceed `max_steps`,
**so that** pathological or oversized graphs cannot trigger stack overflows or unbounded CPU consumption.

---

## 4. EARS Requirements

### 4.1 Data Contracts & Validation
- **REQ-001**: THE SYSTEM SHALL define `TaskSpec(BaseModel)` in `src/topo_planner/contracts.py` with fields `task_id: str` (length `1..128`) and `depends_on: tuple[str, ...] = ()` (length `0..128`).
- **REQ-002**: THE SYSTEM SHALL define `ExecutionPlan(BaseModel)` in `src/topo_planner/contracts.py` with fields `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (`>= 1`).
- **REQ-003**: WHEN unexpected or extra fields are supplied to `TaskSpec` or `ExecutionPlan`, THE SYSTEM SHALL reject instantiation with a Pydantic `ValidationError` (`extra="forbid"`).
- **REQ-004**: WHEN `TaskSpec.task_id` has length `< 1` or `> 128`, or `TaskSpec.depends_on` has length `> 128`, THE SYSTEM SHALL reject instantiation with a Pydantic `ValidationError`.

### 4.2 Input & Step-Budget Validation
- **REQ-005**: WHEN `max_steps` is a `bool`, not an `int`, `< 1`, or `> 1_000_000`, THE SYSTEM SHALL raise `ValueError` with a descriptive message.
- **REQ-006**: WHEN `tasks` is empty (`len(tasks) == 0`), THE SYSTEM SHALL raise `ValueError`.
- **REQ-007**: WHEN two or more `TaskSpec` entries in `tasks` share the same `task_id`, THE SYSTEM SHALL raise `ValueError` identifying the duplicate `task_id`.
- **REQ-008**: WHEN any `task.depends_on` contains a `dep_id` equal to `task.task_id` (self-loop), THE SYSTEM SHALL raise `ValueError` identifying the self-loop.
- **REQ-009**: WHEN any `task.depends_on` references a `dep_id` not present among the defined `task_id`s in `tasks`, THE SYSTEM SHALL raise `ValueError` identifying the unknown dependency.
- **REQ-010**: WHEN a task lists the same valid dependency ID multiple times in `depends_on`, THE SYSTEM SHALL deduplicate the dependency edge so in-degree counts remain accurate.

### 4.3 Topological Ordering, Cycle Detection & Critical-Path Depth
- **REQ-011**: THE SYSTEM SHALL compute `ordered_task_ids` using Kahn's algorithm backed by a min-heap (`heapq`), always popping the lexicographically smallest ready `task_id` (in-degree `0`) next.
- **REQ-012**: WHEN the dependency graph contains any cycle (preventing all tasks from reaching in-degree `0`), THE SYSTEM SHALL raise `ValueError` indicating a cycle was detected.
- **REQ-013**: THE SYSTEM SHALL compute `layer_count` iteratively during topological traversal without recursion as:
  - `depth(t) = 1` when `deps(t)` is empty;
  - `depth(t) = 1 + max(depth(d) for d in deps(t))` otherwise;
  - `layer_count = max(depth(t) for t in tasks)`.
- **REQ-014**: THE SYSTEM SHALL maintain an explicit loop iteration counter across graph construction and Kahn traversal loops; WHEN the counter exceeds `max_steps`, THE SYSTEM SHALL immediately abort and raise `ValueError`.
- **REQ-015**: THE SYSTEM SHALL NOT use recursion in `compile_execution_plan`, ensuring deep linear chains (e.g., depth `> 2000`) succeed without hitting Python's recursion limit (provided `max_steps` is sufficient).

---

## 5. Acceptance Scenarios

#### Scenario: Independent tasks produce lexicographical order and layer_count 1
- **GIVEN** tasks `[TaskSpec(task_id="charlie"), TaskSpec(task_id="alpha"), TaskSpec(task_id="bravo")]`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("alpha", "bravo", "charlie"), layer_count=1)`.

#### Scenario: Diamond DAG computes lexicographically smallest Kahn order and critical-path depth
- **GIVEN** tasks:
  - `TaskSpec(task_id="d", depends_on=("b", "c"))`
  - `TaskSpec(task_id="c", depends_on=("a",))`
  - `TaskSpec(task_id="b", depends_on=("a",))`
  - `TaskSpec(task_id="a")`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("a", "b", "c", "d")` and `layer_count` is `3`.

#### Scenario: Lexicographical tie-breaking across newly unlocked tasks
- **GIVEN** tasks:
  - `TaskSpec(task_id="b")`
  - `TaskSpec(task_id="c")`
  - `TaskSpec(task_id="a", depends_on=("b",))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** initially ready tasks are `"b"` and `"c"`; popping `"b"` unlocks `"a"`, which is lexicographically smaller than `"c"`, so `ordered_task_ids` is `("b", "a", "c")` and `layer_count` is `2`.

#### Scenario: Uneven parallel branches compute maximum critical-path depth
- **GIVEN** tasks:
  - `TaskSpec(task_id="root")`
  - `TaskSpec(task_id="short", depends_on=("root",))`
  - `TaskSpec(task_id="mid1", depends_on=("root",))`
  - `TaskSpec(task_id="mid2", depends_on=("mid1",))`
  - `TaskSpec(task_id="sink", depends_on=("short", "mid2"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `layer_count` is `4` (`root -> mid1 -> mid2 -> sink`).

#### Scenario: Duplicate dependency entries on a single task are deduplicated
- **GIVEN** tasks `[TaskSpec(task_id="a"), TaskSpec(task_id="b", depends_on=("a", "a"))]`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`.

#### Scenario: Reject empty task tuple
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Reject duplicate task_ids
- **GIVEN** tasks `[TaskSpec(task_id="a"), TaskSpec(task_id="a")]`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Reject unknown dependency ID
- **GIVEN** tasks `[TaskSpec(task_id="a", depends_on=("missing",))]`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Reject self-loop
- **GIVEN** tasks `[TaskSpec(task_id="a", depends_on=("a",))]`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Reject cyclic dependency graph
- **GIVEN** tasks `[TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("a",))]`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError`.

#### Scenario: Reject out-of-range or boolean max_steps
- **GIVEN** a valid task tuple `[TaskSpec(task_id="a")]`
- **WHEN** `compile_execution_plan(tasks, max_steps=0)`, `max_steps=1_000_001`, or `max_steps=True` is called
- **THEN** each call raises `ValueError`.

#### Scenario: Abort when loop iterations exceed max_steps
- **GIVEN** a valid DAG with 20 tasks and dependencies
- **WHEN** `compile_execution_plan(tasks, max_steps=5)` is called
- **THEN** execution aborts and raises `ValueError` indicating the `max_steps` limit was exceeded.

#### Scenario: Deep chain succeeds iteratively without recursion error
- **GIVEN** a linear dependency chain of 2,000 tasks (`t0000 -> t0001 -> ... -> t1999`)
- **WHEN** `compile_execution_plan(tasks, max_steps=50_000)` is called
- **THEN** it completes without `RecursionError` and returns `layer_count == 2000` with `len(ordered_task_ids) == 2000`.

#### Scenario: Contract models enforce length bounds and forbid extra fields
- **GIVEN** `TaskSpec` and `ExecutionPlan` models
- **WHEN** instantiated with `task_id=""`, `task_id="x" * 129`, `depends_on=("a",) * 129`, or an unexpected field `extra_field=1`
- **THEN** Pydantic raises `ValidationError`.

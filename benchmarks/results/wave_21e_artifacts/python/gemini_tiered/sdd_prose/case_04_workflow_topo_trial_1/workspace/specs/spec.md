# Specification: `topo_planner` Deterministic Topological Execution Planner

## 1. Overview

The `topo_planner` package provides a deterministic, bounded-execution topological task planner written for Python 3.14. Given a collection of task specifications and their dependency edges, the planner validates graph integrity, rejects cyclic or malformed graphs, guards against excessive iteration counts, and compiles an `ExecutionPlan` containing the unique lexicographically smallest Kahn topological ordering along with the critical-path node depth (`layer_count`).

## 2. Exact Public Package Layout & Signatures

### Package Structure
- `src/topo_planner/contracts.py`
- `src/topo_planner/planner.py`
- `tests/test_topo_planner.py`

### `src/topo_planner/contracts.py`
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

## 3. User Stories

### US-1: Validated Task and Plan Data Contracts
As a pipeline orchestrator developer, I want strictly typed Pydantic models (`TaskSpec` and `ExecutionPlan`) with length bounds and rejection of unexpected fields, so that malformed task definitions fail fast at the boundary.

### US-2: Deterministic Lexicographical Topological Ordering
As a build and workflow engineer, I want `compile_execution_plan` to always emit the unique lexicographically smallest Kahn topological order, so that execution schedules are reproducible across runs regardless of input ordering.

### US-3: Critical-Path Depth Calculation
As a scheduler operator, I want `ExecutionPlan.layer_count` to report the exact critical-path node depth computed iteratively without recursion, so that I can estimate minimum parallel execution waves safely even on deep DAGs.

### US-4: Graph Integrity and Bounded-Execution Guardrails
As a platform reliability engineer, I want the planner to reject empty task lists, duplicate task IDs, unknown dependencies, self-loops, cycles, invalid `max_steps` bounds, and traversals exceeding `max_steps`, so that invalid or adversarial graphs cannot cause silent corruption, hangs, or stack overflows.

## 4. Functional & EARS Requirements

### 4.1 Data Contracts (`src/topo_planner/contracts.py`)
- **REQ-001**: THE SYSTEM SHALL define `TaskSpec(BaseModel)` with field `task_id: str` constrained to length `1..128` inclusive.
- **REQ-002**: THE SYSTEM SHALL define `TaskSpec.depends_on: tuple[str, ...]` defaulting to `()` and constrained to length `0..128` inclusive.
- **REQ-003**: THE SYSTEM SHALL define `ExecutionPlan(BaseModel)` with fields `ordered_task_ids: tuple[str, ...]` and `layer_count: int` (`>= 1`).
- **REQ-004**: WHEN an unexpected or unknown field is supplied to `TaskSpec` or `ExecutionPlan`, THE SYSTEM SHALL reject instantiation with a Pydantic `ValidationError` (`extra="forbid"`).

### 4.2 Input & Graph Validation (`src/topo_planner/planner.py`)
- **REQ-005**: WHEN `max_steps` is less than `1` or greater than `1_000_000` (or not a valid integer / is a `bool`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-006**: WHEN `tasks` is empty (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-007**: WHEN two or more `TaskSpec` entries share the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the duplicate `task_id`.
- **REQ-008**: WHEN any `TaskSpec.depends_on` contains its own `task_id` (self-loop), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-009**: WHEN any `TaskSpec.depends_on` references a `task_id` not defined in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the unknown dependency ID.
- **REQ-010**: WHEN the dependency graph contains any directed cycle of length `>= 2`, THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-011**: WHEN a single `TaskSpec.depends_on` contains duplicate dependency IDs pointing to the same valid task, THE SYSTEM SHALL deduplicate the edge so in-degree and topological traversal remain exact.

### 4.3 Topological Ordering, Critical Path & Bounded Execution
- **REQ-012**: WHEN compiling a valid DAG, THE SYSTEM SHALL execute an iterative Kahn's algorithm backed by a min-heap, always popping the lexicographically smallest ready `task_id`, producing the unique lexicographically smallest valid topological order in `ExecutionPlan.ordered_task_ids`.
- **REQ-013**: WHEN compiling a valid DAG, THE SYSTEM SHALL compute `ExecutionPlan.layer_count` iteratively (without recursion) as `1` when no dependencies exist, and otherwise `max_{t in tasks}(1 + max_{d in deps(t)} depth(d))` where `depth(t) = 1` for tasks with no dependencies.
- **REQ-014**: WHEN loop iterations during graph construction or Kahn traversal exceed `max_steps`, THE SYSTEM SHALL abort immediately and raise a descriptive `ValueError` without completing an unbounded loop.
- **REQ-015**: THE SYSTEM SHALL NOT use unbounded recursion or silently swallow exceptions (`except Exception: pass`).

## 5. Acceptance Scenarios

#### Scenario: Independent tasks produce lexicographically smallest order with layer_count 1
- GIVEN `tasks = (TaskSpec(task_id="charlie"), TaskSpec(task_id="alpha"), TaskSpec(task_id="bravo"))`
- WHEN `compile_execution_plan(tasks)` is called
- THEN it returns `ExecutionPlan(ordered_task_ids=("alpha", "bravo", "charlie"), layer_count=1)`.

#### Scenario: Diamond DAG respects dependencies and breaks ties lexicographically
- GIVEN tasks `a` (no deps), `c` (depends on `a`), `b` (depends on `a`), and `d` (depends on `b`, `c`)
- WHEN `compile_execution_plan(tasks)` is called
- THEN it returns `ExecutionPlan(ordered_task_ids=("a", "b", "c", "d"), layer_count=3)`.

#### Scenario: Lexicographical tie-breaking picks newly unlocked smaller task over waiting larger task
- GIVEN tasks `z` (no deps), `m` (no deps), and `a` (depends on `m`)
- WHEN `compile_execution_plan(tasks)` is called
- THEN `m` is popped before `z`, unlocking `a`, and `a` is popped before `z`, returning `ExecutionPlan(ordered_task_ids=("m", "a", "z"), layer_count=2)`.

#### Scenario: Duplicate dependency entries on a single task are deduplicated
- GIVEN tasks `a` (no deps) and `b` (depends_on `("a", "a")`)
- WHEN `compile_execution_plan(tasks)` is called
- THEN it succeeds and returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`.

#### Scenario: Empty tasks tuple is rejected
- GIVEN `tasks = ()`
- WHEN `compile_execution_plan(tasks)` is called
- THEN it raises `ValueError`.

#### Scenario: Duplicate task_id is rejected
- GIVEN `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- WHEN `compile_execution_plan(tasks)` is called
- THEN it raises `ValueError`.

#### Scenario: Unknown dependency ID is rejected
- GIVEN `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- WHEN `compile_execution_plan(tasks)` is called
- THEN it raises `ValueError`.

#### Scenario: Self-loop is rejected
- GIVEN `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- WHEN `compile_execution_plan(tasks)` is called
- THEN it raises `ValueError`.

#### Scenario: Multi-node cycle is rejected
- GIVEN tasks `a` (depends on `b`) and `b` (depends on `a`)
- WHEN `compile_execution_plan(tasks)` is called
- THEN it raises `ValueError`.

#### Scenario: Invalid max_steps bounds are rejected
- GIVEN a valid task list and `max_steps = 0` or `max_steps = 1_000_001`
- WHEN `compile_execution_plan(tasks, max_steps=max_steps)` is called
- THEN it raises `ValueError`.

#### Scenario: Execution exceeding max_steps is rejected
- GIVEN a valid DAG requiring more loop iterations than `max_steps` (e.g., 5 tasks with `max_steps=2`)
- WHEN `compile_execution_plan(tasks, max_steps=2)` is called
- THEN it raises `ValueError`.

#### Scenario: Deep linear chain computes exact layer_count without recursion limit error
- GIVEN a linear chain of 2,000 tasks `t0000 -> t0001 -> ... -> t1999` with `max_steps=100_000`
- WHEN `compile_execution_plan(tasks, max_steps=100_000)` is called
- THEN it succeeds without hitting Python's recursion limit and returns `layer_count == 2000`.

#### Scenario: Contract field bounds and extra fields are enforced
- GIVEN `TaskSpec(task_id="")`, `TaskSpec(task_id="x" * 129)`, `TaskSpec(task_id="a", depends_on=("d",) * 129)`, or `TaskSpec(task_id="a", unexpected=1)`
- WHEN instantiation is attempted
- THEN Pydantic raises `ValidationError`.

## 6. Verification & Governance Constraints
- Target Python 3.14 with full static type annotations.
- All unit tests live in `tests/test_topo_planner.py` and run via `pytest`.
- No floating-point arithmetic, no silent exception swallowing, and no unbounded recursion.

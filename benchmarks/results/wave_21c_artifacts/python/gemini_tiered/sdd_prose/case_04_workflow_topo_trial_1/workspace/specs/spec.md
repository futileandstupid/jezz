# Specification: `topo_planner` Deterministic Topological Execution Planner

## 1. Overview

`topo_planner` is a Python 3.14 package that validates a directed acyclic graph (DAG) of task specifications and compiles a deterministic `ExecutionPlan`. It guarantees the unique lexicographically smallest Kahn topological ordering and computes the exact integer critical-path node depth (`layer_count`) iteratively without recursion, enforcing strict input validation, cycle detection, and bounded loop execution.

---

## 2. Public Module Layout & Exact Signatures

### 2.1 Package & File Layout

- `src/topo_planner/__init__.py` — Package exports for `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan`.
- `src/topo_planner/contracts.py` — Pydantic v2 data models (`TaskSpec`, `ExecutionPlan`).
- `src/topo_planner/planner.py` — Deterministic Kahn topological planner (`compile_execution_plan`).
- `tests/test_topo_planner.py` — `pytest` verification suite covering normal flows, determinism, depth calculation, boundary conditions, and error paths.

### 2.2 Public Types (`src/topo_planner/contracts.py`)

```python
from pydantic import BaseModel, ConfigDict, Field

class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)


class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int
```

### 2.3 Public Functions (`src/topo_planner/planner.py`)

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

## 3. Persona User Stories

### US-1: Deterministic Workflow Execution Ordering
**As a** workflow orchestration engineer,
**I want** to compile a collection of `TaskSpec` items with declared dependencies into a deterministic, lexicographically smallest topological execution order,
**so that** identical task graphs always execute in the exact same reproducible sequence across environments and runs.

### US-2: Critical-Path Depth Calculation
**As a** pipeline capacity planner,
**I want** the compiled `ExecutionPlan` to report the exact integer critical-path node depth (`layer_count`) computed iteratively,
**so that** I can determine the minimum number of sequential execution layers without risking stack overflow on deep task chains.

### US-3: Fail-Fast Graph & Input Validation
**As a** platform reliability engineer,
**I want** malformed schemas, empty task sets, duplicate task IDs, unknown dependencies, self-loops, and dependency cycles to be rejected with descriptive `ValueError` exceptions,
**so that** invalid workflow definitions fail fast before any task is scheduled.

### US-4: Bounded Execution Safety
**As a** security and SRE engineer,
**I want** `compile_execution_plan` to enforce an explicit `max_steps` iteration budget within `1..1_000_000`,
**so that** pathological or unexpectedly large dependency graphs cannot cause unbounded CPU consumption.

---

## 4. Functional & Non-Functional Requirements (EARS)

### 4.1 Data Contracts & Schema Containment

- **REQ-001**: WHEN a `TaskSpec` is instantiated, THE SYSTEM SHALL enforce `task_id` as a `str` with length between `1` and `128` characters inclusive (`1 <= len(task_id) <= 128`).
- **REQ-002**: WHEN a `TaskSpec` is instantiated without `depends_on`, THE SYSTEM SHALL default `depends_on` to an empty tuple `()`.
- **REQ-003**: WHEN a `TaskSpec` is instantiated with `depends_on`, THE SYSTEM SHALL enforce `depends_on` as a `tuple[str, ...]` with length between `0` and `128` items inclusive (`0 <= len(depends_on) <= 128`).
- **REQ-004**: WHEN a `TaskSpec` or `ExecutionPlan` receives unexpected or extra fields (e.g., via JSON or keyword arguments), THE SYSTEM SHALL reject the input (`extra="forbid"`).
- **REQ-005**: THE SYSTEM SHALL represent `ExecutionPlan` with `ordered_task_ids: tuple[str, ...]` and `layer_count: int` using exact integer arithmetic with no floating-point operations.

### 4.2 Input & Graph Validation

- **REQ-006**: WHEN `compile_execution_plan` is called with `max_steps < 1` or `max_steps > 1_000_000` (or a boolean masquerading as `int`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-007**: WHEN `compile_execution_plan` is called with an empty `tasks` tuple (`len(tasks) == 0`), THE SYSTEM SHALL raise a descriptive `ValueError`.
- **REQ-008**: WHEN `tasks` contains two or more `TaskSpec` items with the same `task_id`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the duplicate `task_id`.
- **REQ-009**: WHEN any `TaskSpec.depends_on` references a task ID not present in `tasks`, THE SYSTEM SHALL raise a descriptive `ValueError` identifying the unknown dependency ID.
- **REQ-010**: WHEN any `TaskSpec.depends_on` contains its own `task_id` (a self-loop), THE SYSTEM SHALL raise a descriptive `ValueError` identifying the self-looping `task_id`.
- **REQ-011**: WHEN the dependency graph contains a cycle of length 2 or greater, THE SYSTEM SHALL raise a descriptive `ValueError` indicating that a dependency cycle was detected.
- **REQ-012**: WHEN a single `TaskSpec.depends_on` lists the same prerequisite `task_id` more than once, THE SYSTEM SHALL deduplicate that prerequisite edge so in-degree and depth calculations treat it as a single dependency.

### 4.3 Topological Ordering & Critical-Path Depth

- **REQ-013**: WHEN `tasks` forms a valid DAG within `max_steps`, THE SYSTEM SHALL emit `ordered_task_ids` as the unique lexicographically smallest Kahn topological order by always popping the lexicographically smallest ready `task_id` (e.g., via a min-heap `heapq`).
- **REQ-014**: WHEN no task in `tasks` has any dependencies, THE SYSTEM SHALL set `layer_count` to `1`.
- **REQ-015**: WHEN one or more tasks have dependencies, THE SYSTEM SHALL compute `depth(t) = 1` if `deps(t)` is empty else `1 + max(depth(d) for d in deps(t))`, and SHALL set `layer_count = max(depth(t) for t in tasks)`.
- **REQ-016**: THE SYSTEM SHALL compute both topological ordering and `layer_count` iteratively without recursion so deep linear chains do not hit Python's recursion limit.

### 4.4 Bounded Execution Guard

- **REQ-017**: WHILE iterating over tasks, dependencies, or Kahn queue/adjacency transitions inside `compile_execution_plan`, THE SYSTEM SHALL increment an exact integer step counter and, IF the step count exceeds `max_steps`, THE SYSTEM SHALL immediately raise a descriptive `ValueError`.

---

## 5. Acceptance Scenarios

#### Scenario: Single independent task
- **GIVEN** `tasks = (TaskSpec(task_id="build"),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("build",), layer_count=1)`.

#### Scenario: Multiple independent tasks sorted lexicographically
- **GIVEN** `tasks = (TaskSpec(task_id="zeta"), TaskSpec(task_id="alpha"), TaskSpec(task_id="mid"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it returns `ExecutionPlan(ordered_task_ids=("alpha", "mid", "zeta"), layer_count=1)`.

#### Scenario: Lexicographically smallest Kahn ordering with branching DAG
- **GIVEN** tasks `"d"` (no deps), `"b"` (depends on `"d"`), `"a"` (depends on `"b"`), and `"c"` (no deps)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** ready tasks initially are `{"c", "d"}`, so `"c"` is popped first, then `"d"`, unlocking `"b"`, then `"b"`, unlocking `"a"`, returning `ordered_task_ids=("c", "d", "b", "a")` and `layer_count=3`.

#### Scenario: Diamond DAG critical-path depth
- **GIVEN** `"start"` (no deps), `"fast"` (depends on `"start"`), `"slow1"` (depends on `"start"`), `"slow2"` (depends on `"slow1"`), and `"end"` (depends on `"fast"`, `"slow2"`)
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** `ordered_task_ids` is `("start", "fast", "slow1", "slow2", "end")` and `layer_count` is `4` (`start -> slow1 -> slow2 -> end`).

#### Scenario: Duplicate dependency entries within a single task
- **GIVEN** `TaskSpec(task_id="a")` and `TaskSpec(task_id="b", depends_on=("a", "a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it deduplicates the edge `a -> b` and returns `ExecutionPlan(ordered_task_ids=("a", "b"), layer_count=2)`.

#### Scenario: Deep linear chain executes without recursion
- **GIVEN** a linear dependency chain of `2_000` tasks (`t_0000` -> `t_0001` -> ... -> `t_1999`), exceeding Python's default recursion limit of `1_000`
- **WHEN** `compile_execution_plan(tasks, max_steps=100_000)` is called
- **THEN** it succeeds iteratively without `RecursionError`, returning `len(ordered_task_ids) == 2_000` and `layer_count == 2_000`.

#### Scenario: Reject empty tasks
- **GIVEN** `tasks = ()`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` indicating that `tasks` must not be empty.

#### Scenario: Reject duplicate task IDs
- **GIVEN** `tasks = (TaskSpec(task_id="a"), TaskSpec(task_id="a"))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` identifying duplicate `task_id` `"a"`.

#### Scenario: Reject unknown depends_on ID
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("missing",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` identifying unknown dependency `"missing"`.

#### Scenario: Reject self-loop
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("a",)),)`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` identifying self-loop on `"a"`.

#### Scenario: Reject multi-node cycle
- **GIVEN** `tasks = (TaskSpec(task_id="a", depends_on=("b",)), TaskSpec(task_id="b", depends_on=("c",)), TaskSpec(task_id="c", depends_on=("a",)))`
- **WHEN** `compile_execution_plan(tasks)` is called
- **THEN** it raises `ValueError` indicating a dependency cycle.

#### Scenario: Reject invalid max_steps bounds
- **GIVEN** `max_steps = 0` or `max_steps = 1_000_001` or `max_steps = True`
- **WHEN** `compile_execution_plan(tasks, max_steps=max_steps)` is called
- **THEN** it raises `ValueError` indicating `max_steps` must be an integer in `1..1_000_000`.

#### Scenario: Reject execution exceeding max_steps
- **GIVEN** a valid DAG requiring more loop iterations than `max_steps` (e.g., 10 tasks with `max_steps=5`)
- **WHEN** `compile_execution_plan(tasks, max_steps=5)` is called
- **THEN** it raises `ValueError` indicating that execution exceeded `max_steps`.

#### Scenario: Reject invalid TaskSpec contract fields
- **GIVEN** `task_id=""`, `task_id="x" * 129`, `depends_on=tuple(f"t{i}" for i in range(129))`, or an extra unexpected field `unknown=1`
- **WHEN** `TaskSpec(...)` is instantiated
- **THEN** Pydantic raises `ValidationError`.

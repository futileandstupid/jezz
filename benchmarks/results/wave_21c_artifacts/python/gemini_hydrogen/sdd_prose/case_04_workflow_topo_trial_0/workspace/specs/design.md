# design.md
# Design: topo_planner

## 1. Overview & Architectural Goals

`topo_planner` is a Python 3.14 package that validates directed acyclic task dependency graphs and compiles deterministic execution plans. The design emphasizes:

- **Strict Schema Boundaries:** Immutable, extra-field-forbidding Pydantic v2 models (`TaskSpec`, `ExecutionPlan`) in `contracts.py`.
- **Deterministic Ordering:** Lexicographically smallest Kahn topological sort via a binary min-heap (`heapq`).
- **Iterative Critical-Path Depth:** Single-pass dynamic programming over the topological order to compute `layer_count` without recursion, safely handling deep DAGs (e.g., 2,500+ nodes).
- **Bounded Execution & Fail-Fast Validation:** Explicit `max_steps` loop-iteration accounting and descriptive `ValueError` exceptions for all structural, referential, cyclic, and bound violations.

## 2. Module Architecture

```
src/topo_planner/
├── contracts.py   # Pydantic v2 data models (TaskSpec, ExecutionPlan)
└── planner.py     # Graph validation, Kahn topological sort, critical-path depth
tests/
└── test_topo_planner.py  # Pytest unit and edge-case test suite
```

### Module Responsibilities

- **`src/topo_planner/contracts.py`**: Defines the immutable input and output data contracts using `pydantic.BaseModel`, `ConfigDict(extra="forbid", frozen=True)`, and `Field` constraints. Contains no graph-traversal or business logic.
- **`src/topo_planner/planner.py`**: Implements `compile_execution_plan` and cohesive private helper functions for validation, adjacency/in-degree construction, bounded Kahn traversal, and iterative depth computation.
- **`tests/test_topo_planner.py`**: Verifies normal DAG compilation, lexicographical tie-breaking, duplicate dependency deduplication, deep linear chains, and all `ValueError` / `ValidationError` failure modes.

## 3. Exact Public Types & Function Signatures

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
) -> ExecutionPlan: ...
```

## 4. Detailed Algorithms & Data Structures

### 4.1 Step-Budget Accounting (`_StepBudget`)

To enforce REQ-9 deterministically across graph construction and topological traversal, a lightweight helper tracks loop iterations against `max_steps`:

- Maintain an integer counter `steps = 0`.
- Each major loop iteration (indexing tasks, wiring edges per task/dependency, popping from the min-heap, relaxing outgoing edges) increments `steps` by `1` via a helper `_consume_step(steps: int, max_steps: int, phase: str) -> int`.
- If `steps > max_steps`, immediately raise `ValueError(f"Execution exceeded max_steps ({max_steps}) during {phase}")`.

### 4.2 Input & Bound Validation

At the start of `compile_execution_plan(tasks, *, max_steps=10_000)`:
1. **Empty Tasks (REQ-3):** If `len(tasks) == 0`, raise `ValueError("tasks must not be empty")`.
2. **Step Bound Range (REQ-4):** If `max_steps < 1 or max_steps > 1_000_000`, raise `ValueError(f"max_steps must be between 1 and 1_000_000, got {max_steps}")`.

### 4.3 Graph Construction & Integrity Checks

1. **Task Indexing & Duplicate Detection (REQ-5):**
   - Iterate over `tasks`, consuming a step per task.
   - Populate `deps_by_task: dict[str, tuple[str, ...]] = {}`.
   - If `task.task_id in deps_by_task`, raise `ValueError(f"Duplicate task_id: {task.task_id!r}")`.
   - Deduplicate `task.depends_on` while preserving or normalizing into a `set[str]` / `tuple[str, ...]` (e.g., `dict.fromkeys(task.depends_on)`) so repeated dependency entries on the same task (e.g., `depends_on=("a", "a")`) do not inflate `in_degree`.

2. **Adjacency & Referential Integrity (REQ-6, REQ-7):**
   - Initialize `dependents: dict[str, list[str]] = {tid: [] for tid in deps_by_task}` and `in_degree: dict[str, int] = {tid: 0 for tid in deps_by_task}`.
   - For each `task_id, unique_deps` in `deps_by_task.items()`:
     - For each `dep_id` in `unique_deps`:
       - Consume 1 step.
       - If `dep_id == task_id`: raise `ValueError(f"Self-loop detected on task {task_id!r}")` (REQ-7).
       - If `dep_id not in deps_by_task`: raise `ValueError(f"Task {task_id!r} depends on unknown task {dep_id!r}")` (REQ-6).
       - Append `task_id` to `dependents[dep_id]` and increment `in_degree[task_id]` by `1`.

### 4.4 Lexicographically Smallest Kahn Topological Sort (REQ-8, REQ-10)

1. **Heap Initialization:**
   - Collect all `task_id`s with `in_degree[task_id] == 0` into `ready_heap: list[str]`.
   - Call `heapq.heapify(ready_heap)`.
2. **Bounded Traversal:**
   - Initialize `ordered: list[str] = []`.
   - While `ready_heap` is non-empty:
     - Consume 1 step.
     - Pop `current = heapq.heappop(ready_heap)` (always the lexicographically smallest ready `task_id`).
     - Append `current` to `ordered`.
     - For each `dependent` in `dependents[current]`:
       - Consume 1 step.
       - Decrement `in_degree[dependent] -= 1`.
       - If `in_degree[dependent] == 0`: `heapq.heappush(ready_heap, dependent)`.
3. **Cycle Detection (REQ-8):**
   - If `len(ordered) != len(deps_by_task)`:
     - Identify remaining nodes with `in_degree[tid] > 0` (sorted for deterministic error reporting) and raise `ValueError(f"Dependency cycle detected involving tasks: {', '.join(blocked)}")`.

### 4.5 Iterative Critical-Path Depth Calculation (REQ-11, REQ-12)

Because `ordered` is a valid topological ordering, every dependency `d` of task `t` appears strictly before `t` in `ordered`. Thus, `depth` can be computed iteratively in a single forward pass without recursion:

```python
depth: dict[str, int] = {}
for task_id in ordered:
    steps = _consume_step(steps, max_steps, "depth calculation")
    deps = unique_deps_by_task[task_id]
    if not deps:
        depth[task_id] = 1
    else:
        depth[task_id] = 1 + max(depth[dep_id] for dep_id in deps)
layer_count = max(depth.values())
```

- **Complexity:** $O((V + E) \log V)$ time due to min-heap operations and $O(V + E)$ space, with $O(1)$ call-stack depth.
- **Return Value:** `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)`.

## 5. Error Handling & Edge Cases

| Condition | Requirement | Exception Type | Behavior |
|---|---|---|---|
| Invalid `TaskSpec` fields / extra keys | REQ-1 | `pydantic.ValidationError` | Rejected at model instantiation |
| Invalid `ExecutionPlan` fields / extra keys | REQ-2 | `pydantic.ValidationError` | Rejected at model instantiation |
| `len(tasks) == 0` | REQ-3 | `ValueError` | Descriptive message before graph build |
| `max_steps < 1` or `max_steps > 1_000_000` | REQ-4 | `ValueError` | Descriptive message before graph build |
| Duplicate `task_id` | REQ-5 | `ValueError` | Reports offending `task_id` |
| Unknown `depends_on` ID | REQ-6 | `ValueError` | Reports `task_id` and missing `dep_id` |
| Self-loop (`dep_id == task_id`) | REQ-7 | `ValueError` | Reports self-referencing `task_id` |
| Cycle of length >= 2 | REQ-8 | `ValueError` | Reports tasks remaining with `in_degree > 0` |
| Loop iterations > `max_steps` | REQ-9 | `ValueError` | Reports `max_steps` limit and phase |
| Duplicate `depends_on` entries on one task | Scenario 10 | None (valid) | Deduplicated prior to `in_degree` / edge wiring |
| Deep linear chain (e.g., 2,500 nodes) | REQ-12 | None (valid) | Iterative pass avoids `RecursionError` |

## 6. Verification Strategy (`tests/test_topo_planner.py`)

Unit tests using `pytest` will cover:
1. **Contract Validation:** `TaskSpec` and `ExecutionPlan` enforce field lengths, `layer_count >= 1`, immutability (`frozen=True`), and `extra="forbid"`.
2. **Happy Paths:**
   - Diamond/multi-layer DAG returning lexicographically smallest Kahn order and exact `layer_count`.
   - Independent tasks returning sorted `ordered_task_ids` and `layer_count == 1`.
   - Duplicate dependency entries on a single `TaskSpec` handled cleanly without corrupting `in_degree`.
   - Deep linear chain of 2,500 tasks completing iteratively with `layer_count == 2500`.
3. **Failure Paths:**
   - Empty `tasks = ()` raises `ValueError`.
   - `max_steps = 0` and `max_steps = 1_000_001` raise `ValueError`.
   - Duplicate `task_id` raises `ValueError`.
   - Unknown `depends_on` reference raises `ValueError`.
   - Self-loop raises `ValueError`.
   - Multi-node cycle (2-node and 3-node) raises `ValueError`.
   - Valid DAG exceeding a tight `max_steps` budget raises `ValueError`.

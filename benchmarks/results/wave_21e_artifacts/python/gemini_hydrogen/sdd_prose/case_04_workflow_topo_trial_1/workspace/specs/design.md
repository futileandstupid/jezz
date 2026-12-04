# design.md
# Design: `topo_planner`

## 1. Architecture Overview

`topo_planner` is a cohesive, pure-Python 3.14 package for validating directed acyclic task dependency graphs and compiling deterministic, bounded execution plans. It separates immutable data contracts from graph compilation and verification:

- **`src/topo_planner/contracts.py`**: Defines strict Pydantic v2 data models (`TaskSpec`, `ExecutionPlan`) with `extra="forbid"` and `frozen=True`.
- **`src/topo_planner/planner.py`**: Implements `compile_execution_plan` and focused private helpers for input validation, deduplicated graph construction, bounded min-heap Kahn topological sorting, cycle detection, and iterative critical-path depth calculation.
- **`tests/test_topo_planner.py`**: `pytest` suite verifying contract boundaries, error handling, lexicographical determinism, critical-path `layer_count`, and deep non-recursive execution.

```text
tuple[TaskSpec, ...], max_steps
        │
        ▼
_validate_inputs()          ──► ValueError (empty tasks, max_steps out of 1..1_000_000)
        │
        ▼
_build_graph()              ──► ValueError (duplicate task_id, self-loop, unknown dep, step budget)
        │
        ▼
_kahn_lexicographical_sort()──► ValueError (cycle detected, step budget)
        │
        ▼
_compute_critical_path_depth()─► ValueError (step budget)
        │
        ▼
ExecutionPlan(ordered_task_ids, layer_count)
```

---

## 2. Exact Public Definitions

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

- **`TaskSpec`** (REQ-1, REQ-2): Immutable specification of a single task node. `task_id` must be 1..128 characters; `depends_on` defaults to `()` with 0..128 entries. Unexpected fields raise `pydantic.ValidationError`.
- **`ExecutionPlan`** (REQ-2, REQ-3): Immutable compiled plan containing the deterministic `ordered_task_ids` tuple and `layer_count >= 1`.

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

- **Constants**:
  - `_MIN_STEPS: int = 1`
  - `_MAX_STEPS_LIMIT: int = 1_000_000`

---

## 3. Algorithms & Internal Design (`planner.py`)

All graph compilation logic is decomposed into single-purpose, explicitly typed helper functions with shallow nesting and early returns.

### 3.1 Step Budget Guardrail (`_consume_step`)

```python
def _consume_step(steps: int, max_steps: int) -> int:
    next_steps = steps + 1
    if next_steps > max_steps:
        raise ValueError(f"Execution step budget exceeded: max_steps={max_steps}")
    return next_steps
```

Every major loop iteration across graph construction, Kahn's traversal, and critical-path depth calculation calls `_consume_step(steps, max_steps)`. This guarantees bounded execution (REQ-12) and ensures that any graph exceeding `max_steps` fails immediately with a descriptive `ValueError`.

### 3.2 Input Validation (`_validate_inputs`)

```python
def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    if max_steps < _MIN_STEPS or max_steps > _MAX_STEPS_LIMIT:
        raise ValueError(
            f"max_steps must be between {_MIN_STEPS} and {_MAX_STEPS_LIMIT}, got {max_steps}"
        )
    if not tasks:
        raise ValueError("tasks must not be empty")
```

Enforces REQ-4 and REQ-5 before any graph allocation occurs.

### 3.3 Graph Construction & Deduplication (`_build_graph`)

1. **Task Registration & Duplicate Detection (REQ-6):**
   Iterate over `tasks`, incrementing `steps` per task. Maintain `known_ids: set[str]`. If `task.task_id in known_ids`, raise `ValueError(f"Duplicate task_id: {task.task_id!r}")`.
2. **Dependency Validation & Edge Deduplication (REQ-7, REQ-8, REQ-11):**
   Initialize:
   - `deps_by_task: dict[str, tuple[str, ...]] = {}`
   - `dependents: dict[str, list[str]] = {t.task_id: [] for t in tasks}`
   - `in_degree: dict[str, int] = {t.task_id: 0 for t in tasks}`
   For each `task` in `tasks`:
   - Deduplicate `task.depends_on` while preserving order via `dict.fromkeys(task.depends_on)`.
   - For each `dep` in unique dependencies:
     - Consume one step (`_consume_step`).
     - If `dep == task.task_id`: raise `ValueError(f"Self-loop detected on task_id: {task.task_id!r}")`.
     - If `dep not in known_ids`: raise `ValueError(f"Task {task.task_id!r} depends on unknown task_id: {dep!r}")`.
     - Append `task.task_id` to `dependents[dep]` and increment `in_degree[task.task_id] += 1`.
   - Store `deps_by_task[task.task_id] = tuple(unique_deps)`.
3. Return `(deps_by_task, dependents, in_degree, steps)`.

### 3.4 Lexicographical Kahn Topological Sort (`_kahn_lexicographical_sort`)

1. Build initial min-heap:
   `ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]`
   `heapq.heapify(ready_heap)`
2. Maintain `ordered: list[str] = []`.
3. While `ready_heap` is non-empty:
   - Consume one step (`_consume_step`).
   - `current = heapq.heappop(ready_heap)` (always yields the lexicographically smallest ready `task_id`, satisfying REQ-10).
   - `ordered.append(current)`
   - For each `child` in `dependents[current]`:
     - Decrement `in_degree[child] -= 1`.
     - If `in_degree[child] == 0`, call `heapq.heappush(ready_heap, child)`.
4. **Cycle Detection (REQ-9):**
   If `len(ordered) != len(in_degree)`, at least one dependency cycle prevented remaining nodes from reaching zero in-degree. Raise `ValueError("Dependency cycle detected in task graph")`.
5. Return `(tuple(ordered), steps)`.

### 3.5 Iterative Critical-Path Depth Calculation (`_compute_critical_path_depth`)

Computes `layer_count` iteratively in topological order without recursion (REQ-13), preventing `RecursionError` on deep chains (e.g., 2,000+ sequential tasks):

```python
depth: dict[str, int] = {}
for task_id in ordered_ids:
    steps = _consume_step(steps, max_steps)
    deps = deps_by_task[task_id]
    if not deps:
        depth[task_id] = 1
    else:
        depth[task_id] = 1 + max(depth[d] for d in deps)
return max(depth.values())
```

Because `ordered_ids` is a valid topological ordering, every upstream dependency `d` in `deps_by_task[task_id]` is guaranteed to already exist in `depth`.

### 3.6 Complexity

Let $V = |\text{tasks}|$ and $E = \sum |\text{unique depends\_on}|$.
- **Time Complexity:** $O((V + E) \log V)$ due to min-heap operations in Kahn's algorithm.
- **Space Complexity:** $O(V + E)$ for adjacency lists, in-degree map, depth map, and heap.
- **Call Stack Depth:** $O(1)$ (strictly iterative).

---

## 4. Error-Handling Behavior

| Condition | Trigger | Exception Type | Message / Detail |
| --- | --- | --- | --- |
| Invalid `TaskSpec` / `ExecutionPlan` field | `task_id` length outside `1..128`, `depends_on` length `> 128`, `layer_count < 1`, or extra field | `pydantic.ValidationError` | Standard Pydantic field/extra-forbid validation error |
| `max_steps` out of bounds | `max_steps < 1` or `max_steps > 1_000_000` | `ValueError` | Descriptive bounds error including `max_steps` |
| Empty `tasks` | `len(tasks) == 0` | `ValueError` | `"tasks must not be empty"` |
| Duplicate `task_id` | Two or more `TaskSpec` items share `task_id` | `ValueError` | Identifies the duplicate `task_id` |
| Self-loop | `task_id in task.depends_on` | `ValueError` | Identifies the self-looping `task_id` |
| Unknown dependency | `dep not in known_ids` | `ValueError` | Identifies both the referencing `task_id` and unknown `dep` |
| Multi-node cycle | `len(ordered) < len(tasks)` after Kahn traversal | `ValueError` | `"Dependency cycle detected in task graph"` |
| Step budget exceeded | `steps > max_steps` during build, sort, or depth pass | `ValueError` | Identifies `max_steps` budget exhaustion |

---

## 5. Requirements Traceability

| Requirement | Design Component |
| --- | --- |
| REQ-1, REQ-2, REQ-3 | `contracts.TaskSpec`, `contracts.ExecutionPlan` (`extra="forbid"`, `frozen=True`, `Field` bounds) |
| REQ-4, REQ-5 | `planner._validate_inputs` |
| REQ-6, REQ-7, REQ-8, REQ-11 | `planner._build_graph` |
| REQ-9, REQ-10 | `planner._kahn_lexicographical_sort` |
| REQ-12 | `planner._consume_step` |
| REQ-13 | `planner._compute_critical_path_depth` |

---

## 6. Verification Plan (`tests/test_topo_planner.py`)

`pytest` unit tests will cover:
1. **Contract validation**: valid `TaskSpec`/`ExecutionPlan` construction, `frozen=True` immutability, `extra="forbid"`, `task_id` lengths `0`, `1`, `128`, `129`, `depends_on` lengths `0`, `128`, `129`, and `layer_count >= 1`.
2. **Validation failures**: empty `tasks`, `max_steps` at `0` and `1_000_001`, duplicate `task_id`, unknown dependency, self-loop, and 2-node/3-node cycles.
3. **Deduplicated dependencies**: repeated `depends_on` entries for the same upstream task produce accurate `in_degree`, ordering, and `layer_count`.
4. **Bounded execution**: 5-task DAG with `max_steps=3` raises `ValueError`.
5. **Determinism & critical-path depth**: independent tasks (`layer_count == 1`), branching/fork-join lexicographical ordering (`("a", "b", "c", "d")`), and diamond DAG (`layer_count == 4`).
6. **Deep chain stress test**: 2,000-node linear dependency chain completes with `layer_count == 2000` and no `RecursionError`.

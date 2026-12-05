# design.md
# Design: topo_planner

## 1. Architecture Overview

`topo_planner` is a deterministic, bounded-execution topological planning library targeting **Python 3.14**. It separates immutable data contracts from graph compilation logic:

```
src/topo_planner/
├── __init__.py      # Public package re-exports
├── contracts.py     # Pydantic v2 immutable models (TaskSpec, ExecutionPlan)
└── planner.py       # Graph validation, Kahn min-heap sort, iterative critical-path depth
tests/
└── test_topo_planner.py  # Pytest suite covering all EARS requirements & edge cases
```

### Module Responsibilities
- `topo_planner.contracts`: Defines strict, frozen Pydantic `BaseModel` schemas (`TaskSpec`, `ExecutionPlan`) with `extra="forbid"` and field-level bounds.
- `topo_planner.planner`: Implements `compile_execution_plan` and cohesive private helpers for input/bound validation, dependency deduplication, cycle detection, lexicographical Kahn ordering, and iterative critical-path depth calculation.
- `topo_planner.__init__`: Re-exports `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` via `__all__`.

---

## 2. Public Types & Function Signatures

### `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification of a single task and its upstream dependencies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)


class ExecutionPlan(BaseModel):
    """Compiled deterministic execution order and critical-path layer count."""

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
    """Validate a task DAG and compile a deterministic execution plan."""
    ...
```

### `src/topo_planner/__init__.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

__all__ = [
    "ExecutionPlan",
    "TaskSpec",
    "compile_execution_plan",
]
```

---

## 3. Algorithms & Internal Design

### 3.1 Step Budget Enforcement
A centralized helper `_increment_step(steps: int, max_steps: int) -> int` increments the loop counter by `1` and raises `ValueError(f"Execution exceeded max_steps budget ({max_steps})")` whenever `steps > max_steps`. All graph-building and topological-traversal loops advance this shared counter so that both node-heavy and edge-heavy graphs are strictly bounded within `max_steps` (REQ-10).

### 3.2 Input & Bound Validation
Before graph construction:
1. Validate `1 <= max_steps <= 1_000_000`; otherwise raise `ValueError` (REQ-04).
2. Validate `len(tasks) > 0`; otherwise raise `ValueError` (REQ-05).
3. Index tasks into `task_ids: set[str]` while checking for duplicate `task_id` values; if a duplicate is encountered, raise `ValueError` (REQ-06). Increment `steps` per task.

### 3.3 Graph Construction & Dependency Deduplication
For each `task` in `tasks`:
1. Iterate over `task.depends_on` (incrementing `steps` per dependency entry).
2. Reject self-loops (`dep == task.task_id`) with `ValueError` (REQ-08).
3. Reject unknown dependencies (`dep not in task_ids`) with `ValueError` (REQ-07).
4. Deduplicate dependencies per task using a `set[str]` (`unique_deps[task.task_id]`) so duplicate entries in `depends_on` do not inflate `in_degree` or skew depth calculations (REQ-12).
5. Populate:
   - `dependents[dep].append(task.task_id)` (forward adjacency list `dep -> dependent`)
   - `in_degree[task.task_id] = len(unique_deps[task.task_id])`

### 3.4 Lexicographical Kahn's Algorithm & Iterative Depth Calculation
1. **Heap Initialization**: Collect all `task_id`s with `in_degree[task_id] == 0` into `ready_heap: list[str]` and call `heapq.heapify(ready_heap)`.
2. **Iterative Traversal**:
   - Initialize `ordered: list[str] = []` and `depths: dict[str, int] = {}`.
   - While `ready_heap` is non-empty:
     - Increment `steps` (raising `ValueError` if `steps > max_steps`).
     - Pop `current = heapq.heappop(ready_heap)` — guarantees the lexicographically smallest ready `task_id` is always selected next (REQ-11).
     - Append `current` to `ordered`.
     - Compute node depth iteratively without recursion (REQ-13, REQ-14):
       ```python
       deps = unique_deps[current]
       depths[current] = 1 if not deps else 1 + max(depths[d] for d in deps)
       ```
       Because `current` is popped only after all `d in deps` have been processed, `depths[d]` is guaranteed to exist.
     - For each `dependent` in `dependents[current]`:
       - Increment `steps` (raising `ValueError` if `steps > max_steps`).
       - Decrement `in_degree[dependent] -= 1`.
       - If `in_degree[dependent] == 0`, push `heapq.heappush(ready_heap, dependent)`.
3. **Cycle Detection**:
   - If `len(ordered) != len(tasks)`, at least one cycle of length `>= 2` prevented remaining nodes from reaching `in_degree == 0`; raise `ValueError` (REQ-09).
4. **Result Construction**:
   - Compute `layer_count = max(depths.values())` (always `>= 1` since `tasks` is non-empty).
   - Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)`.

### 3.5 Complexity
- **Time Complexity**: $O((V + E) \log V)$, where $V = \text{len}(tasks)$ and $E$ is the total number of dependency entries.
- **Space Complexity**: $O(V + E)$ for adjacency lists, `in_degree`, `unique_deps`, and `depths`.

---

## 4. Error-Handling Matrix

| Condition | Requirement | Exception | Notes |
|---|---|---|---|
| `task_id` length `< 1` or `> 128` | REQ-01 | `pydantic.ValidationError` | Enforced by `TaskSpec.task_id` `Field` |
| `depends_on` length `> 128` | REQ-02 | `pydantic.ValidationError` | Enforced by `TaskSpec.depends_on` `Field` |
| Extra unexpected fields on models | REQ-03 | `pydantic.ValidationError` | Enforced by `ConfigDict(extra="forbid")` |
| `max_steps < 1` or `max_steps > 1_000_000` | REQ-04 | `ValueError` | Checked at entry of `compile_execution_plan` |
| Empty `tasks` tuple | REQ-05 | `ValueError` | Checked at entry of `compile_execution_plan` |
| Duplicate `task_id` in `tasks` | REQ-06 | `ValueError` | Checked during task indexing |
| Unknown `task_id` in `depends_on` | REQ-07 | `ValueError` | Checked during graph construction |
| Self-loop (`dep == task_id`) | REQ-08 | `ValueError` | Checked during graph construction |
| Cycle of length `>= 2` | REQ-09 | `ValueError` | Detected when `len(ordered) != len(tasks)` |
| Loop iterations `> max_steps` | REQ-10 | `ValueError` | Enforced by `_increment_step` across loops |

---

## 5. Verification Plan (`tests/test_topo_planner.py`)

Unit tests using `pytest` will cover:
1. **Model Contracts (REQ-01..03)**: `ValidationError` on empty/overlong `task_id`, `> 128` `depends_on` entries, extra fields on `TaskSpec`/`ExecutionPlan`, and frozen immutability.
2. **Valid Planning Scenarios (REQ-11..14)**:
   - Single task (`layer_count == 1`).
   - Multiple independent tasks (lexicographical ordering, `layer_count == 1`).
   - Diamond DAG (`a -> {b, c} -> d`, order `("a", "b", "c", "d")`, `layer_count == 3`).
   - Asymmetric multi-branch DAG (`a -> b -> c -> d` and `e -> f`, `layer_count == 4`).
   - Duplicate dependency IDs in `depends_on` deduplicated cleanly.
   - Deep linear chain (e.g., 2,000 tasks) verifying iterative depth calculation avoids recursion limits.
3. **Rejection & Bounds Scenarios (REQ-04..10)**:
   - Empty `tasks` tuple.
   - Duplicate `task_id`.
   - Unknown dependency ID.
   - Self-loop.
   - Multi-node cycles (2-node and 3-node).
   - `max_steps` out of range (`0`, `-1`, `1_000_001`) and valid boundary values (`1`, `1_000_000`).
   - Valid graph exceeding tight `max_steps` budget (e.g., 3 tasks with `max_steps=2`).

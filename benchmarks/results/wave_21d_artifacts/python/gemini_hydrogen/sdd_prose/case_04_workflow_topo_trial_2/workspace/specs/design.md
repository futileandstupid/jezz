# design.md
# Design: `topo_planner`

## 1. Module Architecture & Package Layout

`topo_planner` is a lightweight, deterministic DAG topological compiler targeting Python 3.14 and Pydantic v2. It separates data validation contracts from graph compilation and bounded traversal logic.

### Directory Structure
```text
src/
  topo_planner/
    __init__.py
    contracts.py
    planner.py
tests/
  test_topo_planner.py
```

### Module Responsibilities
- **`src/topo_planner/contracts.py`**: Defines immutable, strict Pydantic v2 models (`TaskSpec`, `ExecutionPlan`) enforcing structural and length constraints at instantiation time.
- **`src/topo_planner/planner.py`**: Implements `compile_execution_plan` and focused private helpers for parameter validation, bounded step accounting, DAG adjacency construction, lexicographical Kahn traversal, and iterative critical-path depth calculation.
- **`src/topo_planner/__init__.py`**: Re-exports the public API (`TaskSpec`, `ExecutionPlan`, `compile_execution_plan`).
- **`tests/test_topo_planner.py`**: `pytest` suite verifying contract validation, lexicographical determinism, duplicate-edge deduplication, iterative deep-chain depth calculation, cycle/self-loop rejection, and `max_steps` bounds.

---

## 2. Exact Public Types & Function Definitions

### `src/topo_planner/contracts.py`
```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification of a single task and its upstream dependencies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)


class ExecutionPlan(BaseModel):
    """Compiled deterministic execution order and critical-path layer count."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

### `src/topo_planner/planner.py`
```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

MAX_ALLOWED_STEPS: int = 1_000_000


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic topological execution plan for a task DAG."""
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

### 3.1 Bounded Step Counter (`_StepBudget`)
To enforce **REQ-11** uniformly across all phases without duplicating limit checks:

```python
class _StepBudget:
    """Tracks cumulative iteration steps and aborts when max_steps is exceeded."""

    def __init__(self, max_steps: int) -> None:
        self._max_steps = max_steps
        self._used = 0

    def tick(self) -> None:
        """Advance the step counter by one and raise ValueError if the budget is exceeded."""
        self._used += 1
        if self._used > self._max_steps:
            raise ValueError(
                f"Execution planning exceeded max_steps budget ({self._max_steps})"
            )
```

### 3.2 Input & Parameter Validation (`_validate_inputs`)
1. **Check `max_steps` (REQ-03):**
   - Reject booleans and non-integers: `if isinstance(max_steps, bool) or not isinstance(max_steps, int): raise ValueError(...)`.
   - Reject out-of-range values: `if max_steps < 1 or max_steps > MAX_ALLOWED_STEPS: raise ValueError(...)`.
2. **Check `tasks` non-empty (REQ-04):**
   - `if not tasks: raise ValueError("tasks must not be empty")`.

### 3.3 Graph Construction & Deduplication (`_build_graph`)
Builds canonical graph structures while counting each task and dependency inspection against `_StepBudget`:
1. **Index tasks & detect duplicates (REQ-05):**
   - Iterate `for task in tasks:` -> `budget.tick()`.
   - If `task.task_id in task_ids`: raise `ValueError(f"Duplicate task_id: {task.task_id!r}")`.
   - Record `task_ids.add(task.task_id)` and initialize `dependents[task.task_id] = []`, `unique_deps[task.task_id] = ()`, `in_degree[task.task_id] = 0`.
2. **Validate edges & deduplicate per-task dependencies (REQ-06, REQ-07, REQ-09):**
   - Iterate `for task in tasks:` -> `budget.tick()`.
   - Maintain `seen_deps: list[str] = []` and `seen_set: set[str] = set()` to preserve deterministic order while deduplicating.
   - For each `dep_id in task.depends_on:` -> `budget.tick()`:
     - If `dep_id == task.task_id`: raise `ValueError(f"Self-loop detected on task {task.task_id!r}")`.
     - If `dep_id not in task_ids`: raise `ValueError(f"Task {task.task_id!r} depends on unknown task {dep_id!r}")`.
     - If `dep_id not in seen_set`:
       - `seen_set.add(dep_id)`
       - `seen_deps.append(dep_id)`
       - `dependents[dep_id].append(task.task_id)`
   - Set `unique_deps[task.task_id] = tuple(seen_deps)` and `in_degree[task.task_id] = len(seen_deps)`.

### 3.4 Deterministic Lexicographical Kahn Traversal (`_kahn_sort`)
Uses `heapq` (min-heap of `str` task IDs) to emit the unique lexicographically smallest topological ordering (**REQ-08, REQ-10, REQ-11**):
1. Initialize `ready_heap: list[str] = []`.
   - For `task_id, deg in in_degree.items()` -> `budget.tick()`:
     - If `deg == 0`: `heapq.heappush(ready_heap, task_id)`.
2. Initialize `ordered: list[str] = []`.
3. While `ready_heap` is non-empty:
   - `budget.tick()`
   - `current = heapq.heappop(ready_heap)`
   - `ordered.append(current)`
   - For `downstream_id in dependents[current]`:
     - `budget.tick()`
     - `in_degree[downstream_id] -= 1`
     - If `in_degree[downstream_id] == 0`:
       - `heapq.heappush(ready_heap, downstream_id)`
4. Cycle check (**REQ-10**):
   - If `len(ordered) != len(in_degree)`:
     - `raise ValueError("Cycle detected in task dependency graph")`
5. Return `tuple(ordered)`.

### 3.5 Iterative Critical-Path Layer Depth (`_compute_layer_count`)
Computes critical-path node depth in topological order without recursion (**REQ-11, REQ-12**):
1. Initialize `depths: dict[str, int] = {}` and `max_depth = 1`.
2. For `task_id in ordered_task_ids`:
   - `budget.tick()`
   - `deps = unique_deps[task_id]`
   - If `not deps`:
     - `depth = 1`
   - Else:
     - Compute `dep_max = 0`; for `dep_id in deps`: `budget.tick()`; `dep_max = max(dep_max, depths[dep_id])`.
     - `depth = 1 + dep_max`
   - `depths[task_id] = depth`
   - If `depth > max_depth`: `max_depth = depth`
3. Return `max_depth`.

### 3.6 Complexity
- **Time Complexity:** $O((V + E) \log V)$ due to min-heap operations in Kahn's algorithm, where $V = |\text{tasks}|$ and $E = \sum |\text{unique\_deps}|$.
- **Space Complexity:** $O(V + E)$ for adjacency lists, in-degree map, depth map, and heap.
- **Stack Space:** $O(1)$ (strictly iterative; immune to `RecursionError` on chains of length $\ge 2,000$).

---

## 4. Error-Handling Behavior

| Condition | Requirement | Exception Type | Message / Behavior |
| :--- | :--- | :--- | :--- |
| Invalid `TaskSpec` / `ExecutionPlan` field or extra key | REQ-01, REQ-02 | `pydantic.ValidationError` | Enforced by `Field(...)` and `ConfigDict(extra="forbid", frozen=True)` |
| `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | REQ-03 | `ValueError` | Descriptive message stating valid integer range `1..1_000_000` |
| `tasks` is empty `()` | REQ-04 | `ValueError` | `"tasks must not be empty"` |
| Duplicate `task_id` in `tasks` | REQ-05 | `ValueError` | `f"Duplicate task_id: {task.task_id!r}"` |
| `depends_on` references missing `task_id` | REQ-06 | `ValueError` | `f"Task {task.task_id!r} depends on unknown task {dep_id!r}"` |
| `depends_on` contains `task.task_id` | REQ-07 | `ValueError` | `f"Self-loop detected on task {task.task_id!r}"` |
| Cycle of length $\ge 2$ | REQ-10 | `ValueError` | `"Cycle detected in task dependency graph"` |
| Cumulative steps exceed `max_steps` | REQ-11 | `ValueError` | `f"Execution planning exceeded max_steps budget ({max_steps})"` |

---

## 5. Verification Plan (`tests/test_topo_planner.py`)

Unit tests will cover every acceptance scenario and requirement:
1. **Valid DAG & Determinism (REQ-08, REQ-12):** Verify `("c"<-("a",), "b", "a", "d"<-("b", "c"))` yields `ordered_task_ids=("a", "b", "c", "d")` and `layer_count=3`, regardless of input permutation.
2. **Independent Tasks:** Verify `("z", "m", "a")` yields `("a", "m", "z")` and `layer_count=1`.
3. **Duplicate Dependencies per Task (REQ-09):** Verify `depends_on=("a", "a")` deduplicates cleanly and does not cause false cycle detection or inflated in-degree.
4. **Contract Validation (REQ-01, REQ-02):** Verify `ValidationError` on empty `task_id`, `len(task_id) == 129`, `len(depends_on) == 129`, `extra` kwargs, and frozen mutation.
5. **Rejection Cases (REQ-03..REQ-07, REQ-10, REQ-11):**
   - Empty `tasks=()`
   - Duplicate `task_id`
   - Unknown dependency
   - Self-loop
   - 2-node and 3-node cycles
   - `max_steps` as `0`, `-1`, `1_000_001`, `True`, `False`, `1.5`, and tight `max_steps` exceeded during graph traversal.
6. **Deep Linear Chain (REQ-12):** Verify 2,000-node linear chain with `max_steps=50_000` completes without `RecursionError` and returns `layer_count == 2000`.

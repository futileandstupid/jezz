# design.md
# Design Document: topo_planner

## 1. Architecture Overview

`topo_planner` is a deterministic, iterative DAG execution planner targeting Python 3.14. It separates immutable Pydantic data contracts from graph validation, topological sorting, and critical-path depth calculation.

### 1.1 Module Layout

- `src/topo_planner/contracts.py`: Immutable, strictly validated Pydantic v2 data models (`TaskSpec`, `ExecutionPlan`).
- `src/topo_planner/planner.py`: Deterministic planner entrypoint (`compile_execution_plan`) and cohesive internal helpers for bounded step accounting, graph construction/validation, min-heap Kahn traversal, and iterative critical-path depth computation.
- `tests/test_topo_planner.py`: `pytest` unit test suite covering all EARS requirements and acceptance scenarios.

---

## 2. Public API & Data Contracts

### 2.1 `src/topo_planner/contracts.py`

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

- **Immutability & Strictness:** Both models use `extra="forbid"` and `frozen=True` (REQ-1, REQ-2), raising `pydantic.ValidationError` on unexpected fields, out-of-range lengths, or invalid types.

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

---

## 3. Algorithms & Internal Design

### 3.1 Step Budget Guard (`_StepBudget`)

To enforce REQ-3 and REQ-12 uniformly across all phases without duplicating counter logic, `planner.py` defines a small helper class or closure:

```python
class _StepBudget:
    """Tracks bounded loop iterations and aborts with ValueError when exceeded."""

    def __init__(self, max_steps: int) -> None:
        self._max_steps = max_steps
        self._steps = 0

    def tick(self, count: int = 1) -> None:
        self._steps += count
        if self._steps > self._max_steps:
            raise ValueError(
                f"Execution exceeded max_steps limit ({self._max_steps})"
            )
```

Every iteration in graph construction, Kahn's traversal, and critical-path depth calculation calls `budget.tick()`, guaranteeing immediate termination when total steps exceed `max_steps`.

### 3.2 Input Validation

Before constructing graph structures, `compile_execution_plan` validates:

1. **`max_steps` Bounds (REQ-3):**
   Check `isinstance(max_steps, int) and not isinstance(max_steps, bool) and 1 <= max_steps <= 1_000_000`.
   Note: `bool` is a subclass of `int` in Python, so `isinstance(max_steps, bool)` must be explicitly rejected.
   On failure, raise `ValueError("max_steps must be an integer between 1 and 1_000_000")`.
2. **Non-empty `tasks` (REQ-4):**
   Check `len(tasks) > 0`. On failure, raise `ValueError("tasks must not be empty")`.

### 3.3 Graph Construction & Integrity Checks

Helper `_build_graph(tasks: tuple[TaskSpec, ...], budget: _StepBudget)` constructs:

- `task_ids: set[str]` (or `dict[str, TaskSpec]`) in a first pass:
  - Call `budget.tick()` per task.
  - If `task.task_id` is already in `task_ids`, raise `ValueError(f"Duplicate task_id detected: {task.task_id!r}")` (REQ-5).
- `dependents: dict[str, list[str]] = {tid: [] for tid in task_ids}`
- `in_degree: dict[str, int] = {tid: 0 for tid in task_ids}`
- `deduped_deps: dict[str, tuple[str, ...]] = {}`

In a second pass over `tasks`:
- Call `budget.tick()` per task.
- Deduplicate `task.depends_on` while preserving order using `tuple(dict.fromkeys(task.depends_on))` (REQ-10) or validate each entry before deduplication:
  - For each `dep_id` in `task.depends_on`:
    - Call `budget.tick()` per dependency edge.
    - If `dep_id == task.task_id`: raise `ValueError(f"Self-loop detected for task {task.task_id!r}")` (REQ-6).
    - If `dep_id not in task_ids`: raise `ValueError(f"Task {task.task_id!r} depends on unknown task {dep_id!r}")` (REQ-7).
  - Store `unique_deps = tuple(dict.fromkeys(task.depends_on))` in `deduped_deps[task.task_id]`.
  - For each `dep_id` in `unique_deps`:
    - Append `task.task_id` to `dependents[dep_id]`.
    - Increment `in_degree[task.task_id] += 1`.

This guarantees:
- Duplicate dependency entries on the same task (e.g., `depends_on=("A", "A")`) are counted only once for `in_degree` and `dependents` (REQ-10).
- All self-loops and unknown dependencies fail fast with descriptive `ValueError`s.

### 3.4 Lexicographically Smallest Kahn Topological Sort

Helper `_topological_sort(task_ids: set[str], dependents: dict[str, list[str]], in_degree: dict[str, int], budget: _StepBudget) -> tuple[str, ...]`: 

1. Collect all `tid` with `in_degree[tid] == 0` into `ready_heap: list[str]`.
2. Call `heapq.heapify(ready_heap)`.
3. Initialize `ordered: list[str] = []`.
4. While `ready_heap` is non-empty:
   - Call `budget.tick()`.
   - `current = heapq.heappop(ready_heap)` (always yields the lexicographically smallest ready `task_id`, satisfying REQ-9).
   - `ordered.append(current)`
   - For `dep` in `dependents[current]`:
     - Call `budget.tick()`.
     - `in_degree[dep] -= 1`
     - If `in_degree[dep] == 0`:
       - `heapq.heappush(ready_heap, dep)`
5. Cycle check (REQ-8):
   - If `len(ordered) != len(task_ids)`, at least one cycle prevented remaining nodes from reaching `in_degree == 0`.
   - Raise `ValueError("Cycle detected in task dependency graph")`.
6. Return `tuple(ordered)`.

**Complexity:** $O((V + E) \log V)$ time, $O(V + E)$ space.

### 3.5 Iterative Critical-Path Depth Calculation

Helper `_compute_layer_count(ordered_task_ids: tuple[str, ...], deduped_deps: dict[str, tuple[str, ...]], budget: _StepBudget) -> int`:

1. Initialize `depths: dict[str, int] = {}`.
2. Iterate `tid` in `ordered_task_ids` (already in topological order, so all dependencies of `tid` have already been processed):
   - Call `budget.tick()`.
   - `deps = deduped_deps[tid]`
   - If `not deps`:
     - `depths[tid] = 1`
   - Else:
     - `depths[tid] = 1 + max(depths[d] for d in deps)`
3. Return `max(depths.values())`.

Because this uses a single flat loop over `ordered_task_ids` rather than recursion, deep chains (e.g., 2,000+ nodes) execute in $O(V + E)$ time and $O(V)$ space without hitting Python's recursion limit (REQ-11).

---

## 4. Error Handling Matrix

| Requirement | Condition | Exception Type | Message / Behavior |
|---|---|---|---|
| REQ-1 | Invalid `TaskSpec` field length or extra field | `pydantic.ValidationError` | Standard Pydantic validation error |
| REQ-2 | Invalid `ExecutionPlan` field or extra field | `pydantic.ValidationError` | Standard Pydantic validation error |
| REQ-3 | `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | `ValueError` | Descriptive bounds error |
| REQ-4 | `len(tasks) == 0` | `ValueError` | `"tasks must not be empty"` |
| REQ-5 | Duplicate `task_id` in `tasks` | `ValueError` | Identifies duplicate `task_id` |
| REQ-6 | `task.task_id in task.depends_on` | `ValueError` | Identifies self-loop `task_id` |
| REQ-7 | `dep_id` not present in `tasks` | `ValueError` | Identifies task and unknown dependency |
| REQ-8 | Graph contains a cycle (`len(ordered) < len(tasks)`) | `ValueError` | Indicates cycle detected |
| REQ-12 | Total step budget exceeds `max_steps` | `ValueError` | Indicates `max_steps` exceeded |

---

## 5. Verification Strategy (`tests/test_topo_planner.py`)

Unit tests will verify:
1. **Normal DAGs:**
   - Reverse-ordered linear chain (`C -> B -> A` yields `("A", "B", "C")`, `layer_count=3`).
   - Diamond DAG with tie-breaking (`("start", "branch_a", "branch_z", "end")`, `layer_count=3`).
   - Disconnected independent tasks (`("alpha", "charlie", "delta")`, `layer_count=1`).
   - Duplicate dependency entries within a single `TaskSpec` (`depends_on=("A", "A")`) deduplicated accurately.
2. **Scalability & Non-Recursion:**
   - 2,000-task linear chain completes without `RecursionError` and returns `layer_count=2000`.
3. **Validation & Error Paths:**
   - Empty `tasks=()` raises `ValueError`.
   - Duplicate `task_id` raises `ValueError`.
   - Unknown dependency ID raises `ValueError`.
   - Self-loop raises `ValueError`.
   - 2-node and 3-node cycles raise `ValueError`.
   - Out-of-range `max_steps` (`0`, `-1`, `1_000_001`, `True`, `False`) raises `ValueError`.
   - `max_steps` budget exhaustion (e.g., 10-task DAG with `max_steps=3`) raises `ValueError`.
   - `TaskSpec` and `ExecutionPlan` reject invalid lengths, `layer_count < 1`, and extra fields via `pydantic.ValidationError`.

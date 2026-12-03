# design.md
# Design: `topo_planner`

## 1. Architecture & Module Layout

The `topo_planner` package separates immutable data contracts from bounded, deterministic topological planning logic.

### Package Structure

- `src/topo_planner/__init__.py` — Optional convenience exports (`TaskSpec`, `ExecutionPlan`, `compile_execution_plan`, `__all__`).
- `src/topo_planner/contracts.py` — Pydantic v2 immutable data models (`TaskSpec`, `ExecutionPlan`) enforcing structural validation and `extra="forbid"`.
- `src/topo_planner/planner.py` — Deterministic planner (`compile_execution_plan`) and cohesive private helpers for input validation, deduplicated graph construction, min-heap Kahn topological sorting, and iterative critical-path depth computation.
- `tests/test_topo_planner.py` — `pytest` unit test suite covering all acceptance scenarios, contract constraints, and boundary conditions.

### Dependency Direction

```text
tests/test_topo_planner.py
        │
        ▼
topo_planner.planner  ──▶  topo_planner.contracts
```

`contracts.py` depends only on `pydantic`. `planner.py` depends only on Python 3.14 standard library (`heapq`) and `topo_planner.contracts`.

---

## 2. Public Definitions & Data Contracts

### `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification for a single task and its upstream dependencies."""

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

_MIN_MAX_STEPS: int = 1
_MAX_MAX_STEPS: int = 1_000_000


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile tasks into a deterministic lexicographical ExecutionPlan."""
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

To keep `compile_execution_plan` concise and cohesive, `planner.py` decomposes the workflow into focused private helpers:

1. `_validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None`
2. `_StepBudget` (lightweight internal counter or helper function `_consume_step(steps: int, max_steps: int) -> int`)
3. `_build_graph(tasks: tuple[TaskSpec, ...], max_steps: int) -> tuple[dict[str, int], dict[str, list[str]], int]`
4. `_run_kahn_with_depth(in_degree: dict[str, int], dependents: dict[str, list[str]], steps: int, max_steps: int) -> tuple[tuple[str, ...], int]`

### 3.1 Input & Bound Validation (`REQ-04`, `REQ-05`)

1. Check `max_steps` type and range:
   - In Python, `isinstance(True, int)` is `True`, so explicitly reject booleans:
     `if isinstance(max_steps, bool) or not isinstance(max_steps, int): raise ValueError(...)`
   - Enforce inclusive bounds `1 <= max_steps <= 1_000_000`:
     `if max_steps < _MIN_MAX_STEPS or max_steps > _MAX_MAX_STEPS: raise ValueError(...)`
2. Check `tasks` is non-empty:
   - `if not tasks: raise ValueError("tasks must not be empty")`

### 3.2 Bounded Graph Construction & Dependency Deduplication (`REQ-06`, `REQ-07`, `REQ-08`, `REQ-10`)

1. **Task Registration Pass**:
   - Maintain `task_ids: set[str] = set()` and `steps: int = 0`.
   - For each `task` in `tasks`:
     - `steps += 1`; if `steps > max_steps`, raise `ValueError("execution exceeded max_steps")`.
     - If `task.task_id in task_ids`, raise `ValueError(f"duplicate task_id: {task.task_id!r}")`.
     - Add `task.task_id` to `task_ids`.
2. **Edge & In-Degree Construction Pass**:
   - Initialize `in_degree: dict[str, int] = {task.task_id: 0 for task in tasks}` and `dependents: dict[str, list[str]] = {task.task_id: [] for task in tasks}`.
   - For each `task` in `tasks`:
     - Deduplicate `task.depends_on` preserving order via `dict.fromkeys(task.depends_on)` so repeated dependencies within a single `TaskSpec` do not inflate `in_degree` or duplicate adjacency edges.
     - For each `dep_id` in `dict.fromkeys(task.depends_on)`:
       - `steps += 1`; if `steps > max_steps`, raise `ValueError("execution exceeded max_steps")`.
       - If `dep_id == task.task_id`: raise `ValueError(f"self-loop detected on task_id: {task.task_id!r}")`.
       - If `dep_id not in task_ids`: raise `ValueError(f"unknown dependency {dep_id!r} for task {task.task_id!r}")`.
       - Append `task.task_id` to `dependents[dep_id]` and increment `in_degree[task.task_id] += 1`.

### 3.3 Kahn's Algorithm with Min-Heap & Iterative Depth (`REQ-09`, `REQ-10`, `REQ-11`, `REQ-12`, `REQ-13`)

1. **Initialization**:
   - `ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]`
   - `heapq.heapify(ready_heap)`
   - `depth: dict[str, int] = {tid: 1 for tid in ready_heap}` (tasks with no dependencies have `depth = 1`).
   - `ordered: list[str] = []`
   - `max_depth: int = 1`
2. **Bounded Iterative Traversal**:
   - While `ready_heap` is non-empty:
     - `steps += 1`; if `steps > max_steps`, raise `ValueError("execution exceeded max_steps")`.
     - `current = heapq.heappop(ready_heap)` (guarantees lexicographically smallest ready `task_id`).
     - `ordered.append(current)`
     - `current_depth = depth[current]`
     - If `current_depth > max_depth`: `max_depth = current_depth`
     - For `dependent_id` in `dependents[current]`:
       - `steps += 1`; if `steps > max_steps`, raise `ValueError("execution exceeded max_steps")`.
       - Update iterative critical-path depth:
         `candidate_depth = current_depth + 1`
         `if candidate_depth > depth.get(dependent_id, 1): depth[dependent_id] = candidate_depth`
       - Decrement `in_degree[dependent_id] -= 1`
       - If `in_degree[dependent_id] == 0`:
         `heapq.heappush(ready_heap, dependent_id)`
3. **Cycle Detection**:
   - After the loop, if `len(ordered) != len(in_degree)`:
     - Collect `remaining = sorted(tid for tid, deg in in_degree.items() if deg > 0)`.
     - Raise `ValueError(f"dependency cycle detected involving tasks: {', '.join(remaining)}")`.
4. **Result Construction**:
   - Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

### 3.4 Complexity Analysis

- **Time Complexity:** $O((V + E) \log V)$, where $V = |\text{tasks}|$ and $E$ is the number of deduplicated dependency edges.
- **Space Complexity:** $O(V + E)$ for `in_degree`, `dependents`, `depth`, `ready_heap`, and `ordered`.
- **Recursion Depth:** $O(1)$ (strictly iterative; no recursion).

---

## 4. Error-Handling & Requirement Traceability

| Requirement | Condition | Raised Exception | Location |
| :--- | :--- | :--- | :--- |
| `REQ-01` | `task_id` length `< 1` or `> 128` | `pydantic.ValidationError` | `TaskSpec` (`contracts.py`) |
| `REQ-02` | `depends_on` length `> 128` | `pydantic.ValidationError` | `TaskSpec` (`contracts.py`) |
| `REQ-03` | Unexpected fields on `TaskSpec` or `ExecutionPlan` | `pydantic.ValidationError` | `contracts.py` (`extra="forbid"`) |
| `REQ-04` | `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | `ValueError` | `_validate_inputs` (`planner.py`) |
| `REQ-05` | `tasks` is empty `()` | `ValueError` | `_validate_inputs` (`planner.py`) |
| `REQ-06` | Duplicate `task_id` in `tasks` | `ValueError` | `_build_graph` (`planner.py`) |
| `REQ-07` | `depends_on` references unknown `task_id` | `ValueError` | `_build_graph` (`planner.py`) |
| `REQ-08` | `task_id` depends on itself | `ValueError` | `_build_graph` (`planner.py`) |
| `REQ-09` | Graph contains a cycle of length `>= 2` | `ValueError` | `_run_kahn_with_depth` (`planner.py`) |
| `REQ-10` | Step count exceeds `max_steps` | `ValueError` | `_build_graph` / `_run_kahn_with_depth` |
| `REQ-11` | Valid DAG lexicographical Kahn order | Returns `ExecutionPlan` | `_run_kahn_with_depth` (`planner.py`) |
| `REQ-12` | No dependencies (`layer_count == 1`) | Returns `ExecutionPlan` | `_run_kahn_with_depth` (`planner.py`) |
| `REQ-13` | Iterative critical-path `layer_count` | Returns `ExecutionPlan` | `_run_kahn_with_depth` (`planner.py`) |

---

## 5. Verification Strategy (`tests/test_topo_planner.py`)

The `pytest` suite will verify:
1. **Contract Validation (`REQ-01`..`REQ-03`)**:
   - Empty or >128-char `task_id` rejected with `ValidationError`.
   - `depends_on` with >128 items rejected with `ValidationError`.
   - Extra fields on `TaskSpec` and `ExecutionPlan` rejected with `ValidationError`.
   - Frozen immutability of both models.
2. **Acceptance Scenarios**:
   - Deterministic lexicographical Kahn ordering on branching/independent tasks.
   - Diamond DAG `a -> b -> d`, `a -> c -> d` plus independent `e` -> `ordered_task_ids=("a", "b", "c", "d", "e")`, `layer_count=3`.
   - All independent tasks `(z, m, a)` -> `ordered_task_ids=("a", "m", "z")`, `layer_count=1`.
   - Empty `tasks` -> `ValueError`.
   - Duplicate `task_id` -> `ValueError`.
   - Unknown dependency ID -> `ValueError`.
   - Self-loop -> `ValueError`.
   - Cycle of length >= 2 (2-node and 3-node) -> `ValueError`.
   - Execution exceeding `max_steps` (e.g., 5 tasks with `max_steps=3`) -> `ValueError`.
   - Invalid `max_steps` bounds (`0`, `-1`, `1_000_001`, `True`, `False`) -> `ValueError`.
3. **Additional Edge Cases**:
   - Duplicate entries within a single `TaskSpec.depends_on` (e.g., `depends_on=("a", "a")`) are deduplicated without corrupting `in_degree` or `layer_count`.
   - Single-task DAG returns `ExecutionPlan(ordered_task_ids=("a",), layer_count=1)`.
   - Deep linear chain (e.g., 1,500 tasks, exceeding Python's default recursion limit of 1,000) succeeds iteratively without `RecursionError`.

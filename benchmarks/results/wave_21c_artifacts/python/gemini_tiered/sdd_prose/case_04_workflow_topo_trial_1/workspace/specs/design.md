# Design Document: `topo_planner` Deterministic Topological Execution Planner

## 1. Architecture & Module Layout

`topo_planner` is a minimal, strictly typed Python 3.14 package organized into two focused runtime modules and a single package entry point, keeping data contracts decoupled from graph-planning logic.

```
src/
  topo_planner/
    __init__.py      # Public package re-exports (__all__)
    contracts.py     # Immutable Pydantic v2 data models (TaskSpec, ExecutionPlan)
    planner.py       # Iterative Kahn topological sort & critical-path depth planner
tests/
  test_topo_planner.py  # pytest unit test suite covering all requirements & edge cases
```

### Module Responsibilities

| Module | Responsibility | External Dependencies |
| --- | --- | --- |
| `src/topo_planner/contracts.py` | Defines validated, immutable data contracts (`TaskSpec`, `ExecutionPlan`) with strict schema containment (`extra="forbid"`, `frozen=True`). | `pydantic` (v2) |
| `src/topo_planner/planner.py` | Implements `compile_execution_plan` using an iterative min-heap Kahn algorithm, exact integer critical-path depth propagation, cycle detection, and bounded step accounting. | Python stdlib (`heapq`, `typing`), `topo_planner.contracts` |
| `src/topo_planner/__init__.py` | Exposes the public API surface (`TaskSpec`, `ExecutionPlan`, `compile_execution_plan`) via `__all__`. | `topo_planner.contracts`, `topo_planner.planner` |
| `tests/test_topo_planner.py` | Verifies normal flows, lexicographical determinism, critical-path depth, deep iterative chains, bounded execution, and all error conditions. | `pytest`, `pydantic`, `topo_planner` |

---

## 2. Public Types, Constants, and Function Definitions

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
    layer_count: int
```

**Contract Invariants:**
- `extra="forbid"` rejects any unexpected keyword argument or JSON property with `pydantic.ValidationError` (**REQ-004**).
- `frozen=True` guarantees immutability after construction.
- `TaskSpec.task_id` is constrained to `1 <= len(task_id) <= 128` (**REQ-001**).
- `TaskSpec.depends_on` defaults to `()` and is constrained to `0 <= len(depends_on) <= 128` (**REQ-002**, **REQ-003**).
- `ExecutionPlan.layer_count` is an exact `int`; no `float` values are used anywhere in the package (**REQ-005**).

### 2.2 `src/topo_planner/planner.py`

```python
import heapq
from typing import Final

from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: Final[int] = 1
MAX_MAX_STEPS: Final[int] = 1_000_000
DEFAULT_MAX_STEPS: Final[int] = 10_000


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = DEFAULT_MAX_STEPS,
) -> ExecutionPlan:
    ...
```

### 2.3 `src/topo_planner/__init__.py`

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

## 3. Algorithm & Control Flow (`compile_execution_plan`)

`compile_execution_plan` executes in a single deterministic, non-recursive pipeline with an exact integer step counter guarded against `max_steps`.

### 3.1 Bounded Step Accounting

A local integer counter `steps: int = 0` and an inline helper closure `_consume_step() -> None` enforce **REQ-017**:

```python
steps = 0

def _consume_step() -> None:
    nonlocal steps
    steps += 1
    if steps > max_steps:
        raise ValueError(
            f"Execution exceeded max_steps limit of {max_steps}"
        )
```

`_consume_step()` is invoked on every iteration of:
1. Task indexing (Pass 1)
2. Dependency validation and edge construction (Pass 2)
3. Ready-queue initialization (Pass 3)
4. Min-heap pop and adjacency edge relaxation in Kahn's loop (Pass 4)

For a valid DAG with $V$ tasks, $E_{\text{raw}}$ declared dependency entries, and $E_{\text{unique}}$ deduplicated edges, total steps are strictly bounded by $3V + E_{\text{raw}} + E_{\text{unique}}$.

### 3.2 Step-by-Step Execution Pipeline

1. **Validate `max_steps` Bounds (REQ-006)**
   - Reject `bool` explicitly because `isinstance(True, int)` is `True` in Python:
     ```python
     if isinstance(max_steps, bool) or not isinstance(max_steps, int):
         raise ValueError(
             f"max_steps must be an integer between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps!r}"
         )
     if max_steps < MIN_MAX_STEPS or max_steps > MAX_MAX_STEPS:
         raise ValueError(
             f"max_steps must be between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps}"
         )
     ```

2. **Validate Non-Empty Input (REQ-007)**
   - If `len(tasks) == 0`, raise `ValueError("tasks must not be empty")`.

3. **Pass 1 — Index Tasks & Detect Duplicates (REQ-008, REQ-017)**
   - Initialize:
     - `known_ids: set[str] = set()`
     - `in_degree: dict[str, int] = {}`
     - `dependents: dict[str, list[str]] = {}`
     - `depth: dict[str, int] = {}`
   - For each `task` in `tasks`:
     - Call `_consume_step()`.
     - If `task.task_id in known_ids`, raise `ValueError(f"Duplicate task_id detected: {task.task_id!r}")`.
     - Add `task.task_id` to `known_ids`.
     - Set `in_degree[task.task_id] = 0`, `dependents[task.task_id] = []`, and `depth[task.task_id] = 1`.

4. **Pass 2 — Validate Dependencies, Deduplicate Edges, Build Adjacency Graph (REQ-009, REQ-010, REQ-012, REQ-017)**
   - For each `task` in `tasks`:
     - Create `seen_deps: set[str] = set()` for per-task prerequisite deduplication.
     - For each `dep_id` in `task.depends_on`:
       - Call `_consume_step()`.
       - If `dep_id == task.task_id`, raise `ValueError(f"Self-loop detected for task_id: {task.task_id!r}")`.
       - If `dep_id not in known_ids`, raise `ValueError(f"Unknown dependency {dep_id!r} referenced by task {task.task_id!r}")`.
       - If `dep_id in seen_deps`, `continue` (deduplicate duplicate prerequisite edge so `in_degree` and `dependents` count it once).
       - Add `dep_id` to `seen_deps`.
       - Append `task.task_id` to `dependents[dep_id]`.
       - Increment `in_degree[task.task_id] += 1`.

5. **Pass 3 — Initialize Min-Heap of Zero In-Degree Tasks (REQ-013, REQ-017)**
   - Initialize `ready_heap: list[str] = []`.
   - For `task_id, deg` in `in_degree.items()`:
     - Call `_consume_step()`.
     - If `deg == 0`, call `heapq.heappush(ready_heap, task_id)`.

6. **Pass 4 — Iterative Min-Heap Kahn Sort & Critical-Path Depth Propagation (REQ-013, REQ-014, REQ-015, REQ-016, REQ-017)**
   - Initialize `ordered: list[str] = []` and `layer_count: int = 1`.
   - While `ready_heap` is non-empty:
     - Call `_consume_step()`.
     - `current_id = heapq.heappop(ready_heap)` (guarantees the lexicographically smallest available task is always emitted next).
     - `ordered.append(current_id)`.
     - `current_depth = depth[current_id]`.
     - If `current_depth > layer_count`, update `layer_count = current_depth`.
     - For `dependent_id` in `dependents[current_id]`:
       - Call `_consume_step()`.
       - `candidate_depth = current_depth + 1`.
       - If `candidate_depth > depth[dependent_id]`, update `depth[dependent_id] = candidate_depth`.
       - Decrement `in_degree[dependent_id] -= 1`.
       - If `in_degree[dependent_id] == 0`, call `heapq.heappush(ready_heap, dependent_id)`.

7. **Cycle Detection (REQ-011)**
   - After the heap drains, if `len(ordered) != len(known_ids)`:
     - Collect remaining blocked task IDs (e.g., `sorted(tid for tid, deg in in_degree.items() if deg > 0)`) and raise `ValueError(f"Dependency cycle detected involving tasks: {', '.join(blocked)}")`.

8. **Construct & Return `ExecutionPlan` (REQ-005)**
   - Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)`.

### 3.3 Correctness & Complexity Analysis

- **Lexicographical Uniqueness**: At every step, `ready_heap` holds the exact set of tasks whose prerequisites have all been scheduled. Popping the minimum string via `heapq.heappop` yields the unique lexicographically smallest topological ordering.
- **Critical-Path Depth Invariant**: Every root node starts with `depth[t] = 1`. Because every prerequisite `d` of `t` is popped before `t`, every incoming edge `d -> t` relaxes `depth[t] = max(depth[t], depth[d] + 1)` before `t` is popped. Hence upon popping `t`, `depth[t] == 1` if `deps(t)` is empty else `1 + max(depth[d] for d in deps(t))`, and `layer_count == max(depth[t] for t in tasks)`.
- **Non-Recursive Execution**: All passes use flat `for`/`while` loops and heap operations; stack depth is $O(1)$ regardless of graph chain length.
- **Time Complexity**: $O(V \log V + E_{\text{raw}})$.
- **Space Complexity**: $O(V + E_{\text{unique}})$.

---

## 4. Error-Handling Behavior

No exceptions are swallowed. Every invalid state fails fast with a descriptive exception:

| Condition | Trigger Site | Exception Type | Diagnostic Details |
| --- | --- | --- | --- |
| `task_id` empty or `> 128` chars | `TaskSpec(...)` | `pydantic.ValidationError` | Field constraint violation on `task_id` |
| `depends_on` length `> 128` | `TaskSpec(...)` | `pydantic.ValidationError` | Field constraint violation on `depends_on` |
| Unexpected/extra field on `TaskSpec` or `ExecutionPlan` | Model instantiation / JSON validation | `pydantic.ValidationError` | `extra_forbidden` error |
| `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | `compile_execution_plan` | `ValueError` | Reports invalid `max_steps` and allowed range `1..1_000_000` |
| `tasks` is empty `()` | `compile_execution_plan` | `ValueError` | States `tasks` must not be empty |
| Duplicate `task_id` in `tasks` | `compile_execution_plan` (Pass 1) | `ValueError` | Identifies the duplicate `task_id` |
| Self-loop (`task_id in task.depends_on`) | `compile_execution_plan` (Pass 2) | `ValueError` | Identifies the self-looping `task_id` |
| Unknown dependency ID in `depends_on` | `compile_execution_plan` (Pass 2) | `ValueError` | Identifies the unknown dependency ID and referencing task |
| Multi-node cycle (length `>= 2`) | `compile_execution_plan` (Post-Pass 4) | `ValueError` | Indicates dependency cycle detected and lists blocked task IDs |
| Step counter exceeds `max_steps` | `compile_execution_plan` (Any pass) | `ValueError` | Reports `max_steps` limit exceeded |

---

## 5. Requirement Traceability Matrix

| Requirement | Design Element |
| --- | --- |
| **REQ-001** | `TaskSpec.task_id: str = Field(min_length=1, max_length=128)` |
| **REQ-002** | `TaskSpec.depends_on` default `()` |
| **REQ-003** | `TaskSpec.depends_on: tuple[str, ...] = Field(default=(), max_length=128)` |
| **REQ-004** | `ConfigDict(extra="forbid", frozen=True)` on `TaskSpec` and `ExecutionPlan` |
| **REQ-005** | `ExecutionPlan(ordered_task_ids: tuple[str, ...], layer_count: int)`; pure `int` arithmetic |
| **REQ-006** | Up-front `bool`/type/range check on `max_steps` in `1..1_000_000` |
| **REQ-007** | Up-front `len(tasks) == 0` guard raising `ValueError` |
| **REQ-008** | Pass 1 `known_ids` duplicate detection raising `ValueError` |
| **REQ-009** | Pass 2 `dep_id not in known_ids` check raising `ValueError` |
| **REQ-010** | Pass 2 `dep_id == task.task_id` self-loop check raising `ValueError` |
| **REQ-011** | Post-Pass 4 `len(ordered) != len(known_ids)` cycle check raising `ValueError` |
| **REQ-012** | Pass 2 per-task `seen_deps` set deduplicating repeated prerequisite entries |
| **REQ-013** | Pass 3 & 4 `heapq` min-heap selection of lexicographically smallest ready `task_id` |
| **REQ-014** | Initial `depth[t] = 1` and `layer_count = 1` when no edges exist |
| **REQ-015** | Iterative relaxation `depth[dep] = max(depth[dep], depth[cur] + 1)` and `layer_count = max(depth)` |
| **REQ-016** | Fully iterative loops with zero recursion |
| **REQ-017** | `_consume_step()` called on every loop iteration across all passes |

---

## 6. Verification Plan (`tests/test_topo_planner.py`)

The `pytest` suite will verify:
1. **Contract validation**: `TaskSpec` defaults, boundary lengths (`1`, `128`, `0`, `128`), rejection of `task_id=""`, `len > 128`, `len(depends_on) > 128`, extra fields on both `TaskSpec` and `ExecutionPlan`, and immutability (`frozen=True`).
2. **Ordering & determinism**: single independent task, multiple independent tasks sorted lexicographically, branching DAG lexicographically smallest Kahn ordering, and invariance under different input permutations of `tasks`.
3. **Critical-path depth**: diamond DAG with unequal branch lengths (`layer_count == 4`), disconnected components with differing depths, and duplicate dependency entries within a single task (`depends_on=("a", "a")`).
4. **Iterative scalability**: deep linear chain of `2_000` tasks (`max_steps=100_000`) succeeding without `RecursionError` and returning `layer_count == 2_000`.
5. **Error & boundary paths**: empty `tasks`, duplicate `task_id`, unknown `depends_on`, self-loop, 2-node and 3-node cycles, invalid `max_steps` (`0`, `-1`, `1_000_001`, `True`, `False`), and exceeding `max_steps` on a valid DAG.

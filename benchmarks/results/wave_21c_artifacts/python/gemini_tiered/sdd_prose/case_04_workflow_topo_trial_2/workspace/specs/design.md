# Design Document: `topo_planner`

## 1. Architecture & Module Layout

`topo_planner` is organized as a focused Python 3.14 package with strict separation between immutable data contracts and iterative graph compilation logic.

```
src/
  topo_planner/
    __init__.py        # Public package re-exports
    contracts.py       # Pydantic v2 data models (TaskSpec, ExecutionPlan)
    planner.py         # Validation, bounded Kahn topological sort, critical-path depth
tests/
  test_topo_planner.py # pytest unit and edge-case test suite
```

### Module Responsibilities

| Module | Responsibility |
| --- | --- |
| `src/topo_planner/contracts.py` | Defines strict, immutable Pydantic v2 schemas (`TaskSpec`, `ExecutionPlan`) with length/range constraints and `extra="forbid"`. |
| `src/topo_planner/planner.py` | Implements `compile_execution_plan` using strictly iterative validation, deduplicated adjacency construction, min-heap Kahn topological sorting, iterative DP depth calculation, and bounded step accounting. |
| `src/topo_planner/__init__.py` | Re-exports `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` via `__all__`. |
| `tests/test_topo_planner.py` | Verifies all functional requirements (`REQ-01`–`REQ-15`) and acceptance scenarios with `pytest`. |

---

## 2. Public Types & Function Signatures

### 2.1 `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification for a single workflow task and its upstream dependencies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)


class ExecutionPlan(BaseModel):
    """Deterministic topological execution order and critical-path stage count."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

**Contract Invariants:**
- `extra="forbid"` rejects any unexpected or misspelled fields during instantiation or JSON/dict validation (`REQ-03`).
- `frozen=True` guarantees immutability and hashability of `TaskSpec` and `ExecutionPlan` instances.
- `TaskSpec.task_id` enforces `1 <= len(task_id) <= 128` (`REQ-01`).
- `TaskSpec.depends_on` defaults to `()` and enforces `0 <= len(depends_on) <= 128` (`REQ-01`).
- `ExecutionPlan.layer_count` enforces `layer_count >= 1` (`REQ-02`).

### 2.2 `src/topo_planner/planner.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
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

## 3. Algorithm Design (`compile_execution_plan`)

All graph validation, topological sorting, and critical-path depth calculation are executed iteratively with `O(1)` call-stack depth (zero recursion, satisfying `REQ-15`) and a shared loop-iteration budget (`max_steps`, satisfying `REQ-14`).

### 3.1 Bounded Step Counter

Define a private helper in `planner.py`:

```python
def _consume_step(steps: int, max_steps: int) -> int:
    next_steps = steps + 1
    if next_steps > max_steps:
        raise ValueError(
            f"Graph compilation exceeded max_steps limit of {max_steps}"
        )
    return next_steps
```

Every loop iteration across task indexing, dependency edge validation/construction, ready-queue initialization, and Kahn traversal calls `steps = _consume_step(steps, max_steps)`. Execution aborts immediately on the first iteration where `steps > max_steps`.

### 3.2 Phase 0 — Parameter & Emptiness Validation

1. **Validate `max_steps` (`REQ-04`)**:
   - Reject booleans explicitly because `isinstance(True, int)` is `True` in Python:
     ```python
     if isinstance(max_steps, bool) or not isinstance(max_steps, int):
         raise ValueError("max_steps must be an integer between 1 and 1_000_000 inclusive")
     if max_steps < MIN_MAX_STEPS or max_steps > MAX_MAX_STEPS:
         raise ValueError(
             f"max_steps must be between {MIN_MAX_STEPS} and {MAX_MAX_STEPS} inclusive, got {max_steps}"
         )
     ```
2. **Validate `tasks` non-empty (`REQ-05`)**:
   - If `len(tasks) == 0`, raise `ValueError("tasks must contain at least one TaskSpec")`.

### 3.3 Phase 1 — Task Indexing & Duplicate Detection

Iterate over `tasks` (`V` iterations):
- `steps = _consume_step(steps, max_steps)`
- Maintain `known_tasks: dict[str, TaskSpec] = {}`.
- If `task.task_id in known_tasks`, raise `ValueError(f"Duplicate task_id detected: {task.task_id!r}")` (`REQ-06`).
- Otherwise insert `known_tasks[task.task_id] = task`.
- Initialize:
  - `dependents: dict[str, list[str]] = {tid: [] for tid in known_tasks}` (or populate directly in the same loop).
  - `in_degree: dict[str, int]` with `in_degree[task.task_id] = 0`.
  - `depths: dict[str, int]` with `depths[task.task_id] = 1`.

### 3.4 Phase 2 — Dependency Validation, Deduplication & Adjacency Construction

Iterate over each `task` in `tasks`:
- `steps = _consume_step(steps, max_steps)`
- Track `seen_deps: set[str] = set()` for this task to deduplicate repeated dependency entries (`REQ-09`).
- For each `dep_id` in `task.depends_on`:
  - `steps = _consume_step(steps, max_steps)`
  - **Self-loop check (`REQ-07`)**: If `dep_id == task.task_id`, raise `ValueError(f"Self-loop detected on task {task.task_id!r}")`.
  - **Unknown dependency check (`REQ-08`)**: If `dep_id not in known_tasks`, raise `ValueError(f"Task {task.task_id!r} depends on unknown task_id {dep_id!r}")`.
  - **Edge deduplication (`REQ-09`)**: If `dep_id in seen_deps`, `continue`.
  - Record `seen_deps.add(dep_id)`, append `task.task_id` to `dependents[dep_id]`, and increment `in_degree[task.task_id] += 1`.

### 3.5 Phase 3 — Min-Heap Ready Queue Initialization

Iterate over `task_id, degree` in `in_degree.items()`:
- `steps = _consume_step(steps, max_steps)`
- If `degree == 0`, append `task_id` to `ready_heap: list[str]`.

Call `heapq.heapify(ready_heap)` to establish the min-heap invariant in `O(V)` time.

### 3.6 Phase 4 — Lexicographically Smallest Kahn Traversal & Iterative Critical-Path Depth

Initialize:
- `ordered: list[str] = []`
- `max_depth: int = 1`

While `ready_heap` is non-empty:
1. `steps = _consume_step(steps, max_steps)`
2. `current = heapq.heappop(ready_heap)` — guarantees the lexicographically smallest currently available `task_id` is always emitted next (`REQ-10`).
3. `ordered.append(current)`
4. `current_depth = depths[current]`
5. If `current_depth > max_depth`: `max_depth = current_depth`
6. For each `dependent` in `dependents[current]`:
   - `steps = _consume_step(steps, max_steps)`
   - **Iterative DP depth propagation (`REQ-11`, `REQ-12`)**:
     - `candidate_depth = current_depth + 1`
     - If `candidate_depth > depths[dependent]`: `depths[dependent] = candidate_depth`
   - Decrement `in_degree[dependent] -= 1`.
   - If `in_degree[dependent] == 0`: `heapq.heappush(ready_heap, dependent)`.

**Correctness of Iterative Depth Computation:**
- Every task `t` starts with `depths[t] = 1`.
- If `deps(t)` is empty, `depths[t]` is never updated and remains `1` (`REQ-11`).
- Otherwise, every upstream dependency `d in deps(t)` is popped before `t` reaches `in_degree == 0`. Each pop updates `depths[t] = max(depths[t], depths[d] + 1)`. Therefore, when `t` is popped, `depths[t] == 1 + max_{d in deps(t)} depths[d]` (`REQ-12`).
- Taking `max_depth = max_t(depths[t])` yields the exact critical-path node depth.

### 3.7 Phase 5 — Cycle Detection & Plan Construction

- **Cycle detection (`REQ-13`)**:
  - If `len(ordered) != len(tasks)`, at least one directed cycle exists among the unvisited nodes.
  - Collect `blocked = sorted(tid for tid, deg in in_degree.items() if deg > 0)` for a deterministic diagnostic message and raise:
    ```python
    raise ValueError(
        f"Cycle detected in task dependency graph involving tasks: {', '.join(blocked)}"
    )
    ```
- **Result Construction**:
  - Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

---

## 4. Complexity & Bounded-Step Budget

Let `V = len(tasks)` and `E = sum(len(t.depends_on) for t in tasks)` (with `E_unique <= E` unique edges).

| Metric | Bound | Notes |
| --- | --- | --- |
| Time Complexity | `O((V + E) log V)` | Dominated by `heappush` and `heappop` (`<= V` pushes and `<= V` pops). |
| Space Complexity | `O(V + E_unique)` | Adjacency lists, maps, heap, and output tuple. |
| Call Stack Depth | `O(1)` | Strictly iterative; handles `V = 2,000+` linear chains without `RecursionError`. |
| Total Step Count | `3V + E + V_emitted + E_unique <= 4V + 2E` | For a 2,000-task linear chain (`V=2,000, E=1,999`), total steps = `11,998 <= 20,000`. |

---

## 5. Error-Handling Matrix

| Condition | Requirement | Exception Type | Message Semantics |
| --- | --- | --- | --- |
| `TaskSpec.task_id` empty or `> 128` chars | `REQ-01` | `pydantic.ValidationError` | Pydantic string length violation |
| `TaskSpec.depends_on` length `> 128` | `REQ-01` | `pydantic.ValidationError` | Pydantic tuple length violation |
| `ExecutionPlan.layer_count < 1` | `REQ-02` | `pydantic.ValidationError` | Pydantic `ge=1` violation |
| Extra/unexpected fields on `TaskSpec` or `ExecutionPlan` | `REQ-03` | `pydantic.ValidationError` | Pydantic `extra_forbidden` violation |
| `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | `REQ-04` | `ValueError` | Explains valid integer range `1..1_000_000` |
| `tasks` is empty (`()`) | `REQ-05` | `ValueError` | Explains `tasks` must be non-empty |
| Duplicate `task_id` in `tasks` | `REQ-06` | `ValueError` | Identifies duplicate `task_id` |
| `task_id` appears in its own `depends_on` | `REQ-07` | `ValueError` | Identifies self-loop and `task_id` |
| Dependency ID not present in `tasks` | `REQ-08` | `ValueError` | Identifies task and unknown dependency ID |
| Directed cycle of 2+ tasks | `REQ-13` | `ValueError` | Indicates cycle and lists blocked task IDs |
| Loop iterations exceed `max_steps` | `REQ-14` | `ValueError` | Indicates `max_steps` limit was exceeded |

No exception is ever silently swallowed (`Article V`).

---

## 6. Verification & Test Strategy (`tests/test_topo_planner.py`)

Unit tests using `pytest` will cover:

1. **Contract Validation (`REQ-01`, `REQ-02`, `REQ-03`)**:
   - Valid `TaskSpec` defaults (`depends_on == ()`) and immutability (`frozen=True`).
   - Reject `task_id=""`, `task_id="x" * 129`, `depends_on=("a",) * 129`, and extra fields on both `TaskSpec` and `ExecutionPlan` via `pytest.raises(ValidationError)`.
   - Reject `ExecutionPlan(ordered_task_ids=("a",), layer_count=0)`.
2. **Deterministic Lexicographical Kahn Ordering (`REQ-10`, `REQ-11`)**:
   - Independent tasks `("c", "a", "b")` -> `("a", "b", "c")`, `layer_count=1`.
   - Input-order invariance: shuffling/reversing input task tuples produces identical `ExecutionPlan`.
   - Tie-breaking scenario (`d -> (b, c)`, `b -> (a,)`, `e -> ()`) -> `("a", "b", "c", "d", "e")`, `layer_count=3`.
3. **Critical-Path Depth & Deduplication (`REQ-09`, `REQ-12`)**:
   - Uneven diamond (`start -> fast -> end` and `start -> mid1 -> mid2 -> end`) -> `layer_count=4`.
   - Duplicate dependency entries (`b` depends on `("a", "a")`) -> deduplicated cleanly, `("a", "b")`, `layer_count=2`.
4. **Fault Handling (`REQ-04`, `REQ-05`, `REQ-06`, `REQ-07`, `REQ-08`, `REQ-13`)**:
   - Empty `tasks = ()` -> `ValueError`.
   - Duplicate `task_id` -> `ValueError` naming duplicate ID.
   - Unknown dependency -> `ValueError` naming unknown ID.
   - Self-loop -> `ValueError` mentioning self-loop.
   - Multi-node cycle (`a <-> b`, and 3-node cycle with an acyclic prefix) -> `ValueError` mentioning cycle.
   - Invalid `max_steps`: `0`, `-5`, `1_000_001`, `True`, `False` -> `ValueError`.
5. **Bounded & Iterative Execution (`REQ-14`, `REQ-15`)**:
   - 10-task chain with `max_steps=5` -> `ValueError` mentioning `max_steps`.
   - 2,000-task linear chain with `max_steps=20_000` -> succeeds iteratively without `RecursionError`, `layer_count == 2_000`.

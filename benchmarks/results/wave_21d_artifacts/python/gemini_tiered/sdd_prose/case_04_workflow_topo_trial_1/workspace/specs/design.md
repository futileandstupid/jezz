# Design Document: `topo_planner`

## 1. Architecture Overview

`topo_planner` is a deterministic, strictly bounded topological execution planner for directed acyclic task graphs (DAGs) targeting Python 3.14. It separates immutable Pydantic v2 data contracts from the iterative graph-planning algorithm so that schema validation, graph integrity enforcement, step-budget accounting, lexicographically smallest Kahn ordering, and iterative critical-path depth calculation each remain cohesive and independently testable.

### 1.1 Module Layout

```
src/
  topo_planner/
    __init__.py      # Public package exports (__all__)
    contracts.py     # Immutable Pydantic v2 models: TaskSpec, ExecutionPlan
    planner.py       # Bounded deterministic Kahn planner & iterative depth engine
tests/
  test_topo_planner.py  # pytest unit & edge-case verification suite
```

### 1.2 Dependency Flow

- `topo_planner.contracts` depends only on `pydantic`.
- `topo_planner.planner` depends on Python standard library (`heapq`) and `topo_planner.contracts`.
- `topo_planner.__init__` re-exports `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan`.
- No global mutable state, no recursion, no floating-point arithmetic, and no silent exception swallowing.

---

## 2. Exact Public API & Data Contracts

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

**Contract Invariants (REQ-001, REQ-002, REQ-003):**
- `extra="forbid"` rejects any unexpected keyword argument or JSON field via `pydantic.ValidationError`.
- `frozen=True` guarantees immutability and hashability of `TaskSpec` and `ExecutionPlan`.
- `task_id` length is constrained to `1..128`.
- `depends_on` defaults to `()` and is constrained to `0..128` elements.
- `layer_count` is strictly an integer `>= 1`.

### 2.2 `src/topo_planner/planner.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000
DEFAULT_MAX_STEPS: int = 10_000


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

## 3. Algorithm & Control Flow Design

`compile_execution_plan` executes in five sequential, strictly iterative phases, sharing a single bounded step-budget counter.

### 3.1 Step-Budget Guard (`_StepBudget`)

To enforce REQ-010 consistently across every loop without repeating boilerplate, `planner.py` uses a small cohesive internal helper class `_StepBudget` (or closure) initialized with `max_steps`:

```python
class _StepBudget:
    __slots__ = ("_limit", "_steps")

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._steps = 0

    def consume(self) -> None:
        self._steps += 1
        if self._steps > self._limit:
            raise ValueError(
                f"Execution exceeded max_steps limit of {self._limit}"
            )
```

Every loop iteration across graph construction, heap initialization, node extraction, and edge relaxation calls `budget.consume()`. The moment `self._steps > max_steps`, execution aborts immediately with a descriptive `ValueError`.

### 3.2 Phase 1 — Input Precondition Validation (REQ-004, REQ-005)

1. **Validate `max_steps`**:
   - Check `isinstance(max_steps, bool) or not isinstance(max_steps, int)` or `not (MIN_MAX_STEPS <= max_steps <= MAX_MAX_STEPS)`.
   - Note: `isinstance(True, int)` is `True` in Python, so `bool` is explicitly rejected first.
   - On failure, raise `ValueError("max_steps must be an integer between 1 and 1_000_000")`.
2. **Validate `tasks`**:
   - If `len(tasks) == 0`, raise `ValueError("tasks must not be empty")`.

### 3.3 Phase 2 — Task Indexing & Duplicate Detection (REQ-006, REQ-010)

Iterate over `tasks`:
- Call `budget.consume()`.
- If `task.task_id` is already in `task_ids_seen` (or `in_degree` dict), raise `ValueError(f"Duplicate task_id detected: {task.task_id!r}")`.
- Initialize:
  - `in_degree[task.task_id] = 0`
  - `dependents[task.task_id] = []` (outgoing adjacency list: `prerequisite -> [dependent, ...]`).
  - `depth[task.task_id] = 1` (base critical-path node depth when no dependencies exist).

### 3.4 Phase 3 — Edge Construction, Validation & Deduplication (REQ-007, REQ-008, REQ-010, REQ-012)

For each `task` in `tasks`:
- Maintain a local `seen_deps: set[str] = set()` for this task to deduplicate repeated dependency references in `task.depends_on`.
- For each `dep_id` in `task.depends_on`:
  - Call `budget.consume()`.
  - **Self-loop check (REQ-007)**: If `dep_id == task.task_id`, raise `ValueError(f"Self-loop detected on task {task.task_id!r}")`.
  - **Unknown dependency check (REQ-008)**: If `dep_id not in in_degree`, raise `ValueError(f"Task {task.task_id!r} depends on unknown task_id {dep_id!r}")`.
  - **Deduplication (REQ-012)**: If `dep_id in seen_deps`, skip adding a duplicate edge.
  - Otherwise:
    - `seen_deps.add(dep_id)`
    - `dependents[dep_id].append(task.task_id)`
    - `in_degree[task.task_id] += 1`

### 3.5 Phase 4 — Ready Min-Heap Initialization (REQ-010, REQ-011)

Build the initial frontier of zero in-degree tasks:
- Initialize `ready_heap: list[str] = []`.
- For `task_id, degree` in `in_degree.items()`:
  - Call `budget.consume()`.
  - If `degree == 0`: `heapq.heappush(ready_heap, task_id)`.

### 3.6 Phase 5 — Lexicographically Smallest Kahn Traversal & Iterative Critical-Path Depth (REQ-009, REQ-010, REQ-011, REQ-013)

```python
ordered: list[str] = []
layer_count: int = 1

while ready_heap:
    budget.consume()
    current = heapq.heappop(ready_heap)
    ordered.append(current)

    current_depth = depth[current]
    if current_depth > layer_count:
        layer_count = current_depth

    next_depth = current_depth + 1
    for dependent_id in dependents[current]:
        budget.consume()
        if next_depth > depth[dependent_id]:
            depth[dependent_id] = next_depth
        in_degree[dependent_id] -= 1
        if in_degree[dependent_id] == 0:
            heapq.heappush(ready_heap, dependent_id)
```

**Correctness of Iterative Critical-Path Depth (REQ-013):**
- Every task starts with `depth[t] = 1`.
- In Kahn's algorithm, a task `v` is only popped after every prerequisite `u` in `deps(v)` has been popped and relaxed.
- When each prerequisite `u` relaxes edge `u -> v`, `depth[v]` is updated to `max(depth[v], depth[u] + 1)`.
- Therefore, by the time `v` is popped, `depth[v] == 1` if `deps(v)` is empty, and `depth[v] == 1 + max_{u in deps(v)} depth[u]` otherwise.
- `layer_count` tracks `max_t depth[t]` across all popped tasks; since `tasks` is non-empty and acyclic, `layer_count >= 1`.
- No recursion is used, so chains of thousands of nodes execute in constant call-stack depth.

**Cycle Detection (REQ-009):**
- After the `while ready_heap:` loop terminates, check `if len(ordered) != len(in_degree):`.
- If fewer tasks were ordered than exist in the graph, at least one directed cycle exists (either encompassing the whole graph or inside a disconnected/downstream component).
- Collect the remaining unscheduled task IDs in sorted order (`blocked = sorted(tid for tid, deg in in_degree.items() if deg > 0)`) and raise:
  `ValueError(f"Dependency cycle detected involving tasks: {', '.join(blocked)}")`.

**Return Value:**
- Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)`.

---

## 4. Complexity Analysis

Let $V = |\text{tasks}|$ and $E = \sum_{t} |\text{unique deps}(t)|$ (with raw dependency entries $E_{\text{raw}} = \sum_{t} |\text{depends\_on}(t)|$).

- **Time Complexity**: $O(V \log V + E_{\text{raw}})$.
  - Each task is pushed to and popped from `ready_heap` at most once ($O(V \log V)$).
  - Each raw dependency entry is inspected once during graph construction ($O(E_{\text{raw}})$) and each unique edge is relaxed at most once ($O(E)$).
- **Space Complexity**: $O(V + E)$ for `in_degree`, `dependents`, `depth`, `ready_heap`, and `ordered`.
- **Step Budget Accounting**: Total steps for a valid acyclic graph equals $3V + E_{\text{raw}} + E$ (indexing $V$, scanning edges $E_{\text{raw}}$, initializing heap $V$, popping nodes $V$, relaxing unique edges $E$), strictly bounded by `max_steps`.

---

## 5. Error-Handling Matrix

| Condition | Requirement | Exception | Message / Detail |
| --- | --- | --- | --- |
| `TaskSpec` `task_id` empty or `> 128` chars | REQ-001 | `pydantic.ValidationError` | Pydantic field length violation |
| `TaskSpec` `depends_on` length `> 128` | REQ-001 | `pydantic.ValidationError` | Pydantic tuple length violation |
| Extra unexpected fields on `TaskSpec` / `ExecutionPlan` | REQ-002 | `pydantic.ValidationError` | `extra_forbidden` |
| `ExecutionPlan` `layer_count < 1` | REQ-003 | `pydantic.ValidationError` | Pydantic `ge=1` violation |
| `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | REQ-004 | `ValueError` | Describes inclusive range `1..1_000_000` |
| `tasks` is empty `()` | REQ-005 | `ValueError` | Indicates `tasks` must not be empty |
| Duplicate `task_id` in `tasks` | REQ-006 | `ValueError` | Identifies the duplicate `task_id` |
| `task_id` listed in its own `depends_on` | REQ-007 | `ValueError` | Indicates self-loop on `task_id` |
| `dep_id` in `depends_on` not present in `tasks` | REQ-008 | `ValueError` | Identifies the unknown dependency ID |
| Directed cycle (full or partial/disconnected subgraph) | REQ-009 | `ValueError` | Indicates dependency cycle and affected tasks |
| Iteration count exceeds `max_steps` | REQ-010 | `ValueError` | Indicates execution exceeded `max_steps` |

---

## 6. Verification & Test Plan (`tests/test_topo_planner.py`)

Unit tests authored with `pytest` will cover every requirement and acceptance scenario:

1. **Normal & Ordering Flows**:
   - Independent tasks with no dependencies -> lexicographical order, `layer_count == 1`.
   - Diamond DAG -> `("a", "b", "c", "d")`, `layer_count == 3`.
   - Multi-frontier lexicographical tie-breaking -> `("a", "m", "z", "b")`, `layer_count == 2`.
   - Duplicate prerequisite references within a single task -> deduplicated, exact ordering & depth.
   - Disconnected acyclic components with differing depths -> global lexicographical tie-breaking and `layer_count == max` component depth.
   - Deep linear chain (2,000 tasks) with `max_steps=100_000` -> succeeds iteratively without `RecursionError`, `layer_count == 2000`.
2. **Validation & Fault Handling**:
   - Empty `tasks = ()` -> `ValueError`.
   - Duplicate `task_id` -> `ValueError` mentioning duplicate ID.
   - Self-loop -> `ValueError` mentioning self-loop and task ID.
   - Unknown dependency -> `ValueError` mentioning unknown dependency ID.
   - Multi-node cycle (pure cycle and cycle alongside an acyclic root) -> `ValueError` mentioning cycle.
   - Invalid `max_steps` (`0`, `-1`, `1_000_001`, `True`, `False`) -> `ValueError`.
   - Exceeding `max_steps` (`max_steps=2` on 5 tasks) -> `ValueError`.
3. **Contract Schema Enforcement**:
   - `TaskSpec` rejects `task_id=""`, `len(task_id) == 129`, `len(depends_on) == 129`, and extra fields.
   - `ExecutionPlan` rejects `layer_count=0` and extra fields, and is immutable (`frozen=True`).

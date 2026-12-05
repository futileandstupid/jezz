# Design Document: `topo_planner`

## 1. Architecture Overview

`topo_planner` is a deterministic, bounded, recursion-free topological task planner targeting Python 3.14. Its architecture separates immutable data contracts from graph validation and scheduling logic across two focused modules:

- **`topo_planner.contracts`**: Defines validated, immutable Pydantic v2 data models (`TaskSpec`, `ExecutionPlan`) with strict schema enforcement (`extra="forbid"`, `frozen=True`).
- **`topo_planner.planner`**: Implements `compile_execution_plan`, performing parameter validation, graph construction with per-task dependency deduplication, bounded iteration accounting, lexicographically smallest Kahn topological sorting via a binary min-heap (`heapq`), cycle detection, and iterative critical-path depth computation.
- **`topo_planner.__init__`**: Re-exports the public API surface (`TaskSpec`, `ExecutionPlan`, `compile_execution_plan`).

All calculations use exact integer arithmetic (`int`) and iterative control flow, avoiding floating-point arithmetic and recursion.

## 2. Package Layout

```text
src/
  topo_planner/
    __init__.py      # Public package exports (__all__)
    contracts.py     # Pydantic v2 models: TaskSpec, ExecutionPlan
    planner.py       # Graph validation, bounded Kahn scheduler, critical-path depth
tests/
  test_topo_planner.py  # Pytest unit and acceptance test suite
```

## 3. Public Types, Contracts, and Function Signatures

### 3.1 `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification of a single task and its prerequisite task IDs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(..., min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)


class ExecutionPlan(BaseModel):
    """Immutable compiled execution schedule and critical-path layer count."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(..., ge=1)
```

Contract guarantees:
- `extra="forbid"` rejects unexpected keyword arguments or extra JSON fields with `pydantic.ValidationError` (REQ-004).
- `frozen=True` prevents post-construction mutation.
- `TaskSpec.task_id` enforces `1 <= len(task_id) <= 128` (REQ-001, REQ-002).
- `TaskSpec.depends_on` defaults to `()` and enforces `0 <= len(depends_on) <= 128` (REQ-001, REQ-003).
- `ExecutionPlan.layer_count` enforces `layer_count >= 1` (REQ-005).

### 3.2 `src/topo_planner/planner.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate a task DAG and compute its lexicographically smallest execution plan."""
    ...
```

### 3.3 `src/topo_planner/__init__.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

__all__ = [
    "ExecutionPlan",
    "TaskSpec",
    "compile_execution_plan",
]
```

## 4. Algorithms & Internal Design

### 4.1 Step Budget Accounting (`_StepBudget`)

To enforce REQ-016 deterministically without global state or recursion, `planner.py` uses a small internal helper class `_StepBudget` (single responsibility: bounded iteration counting):

```python
class _StepBudget:
    """Tracks loop iterations and aborts immediately when max_steps is exceeded."""

    __slots__ = ("_limit", "_count")

    def __init__(self, limit: int) -> None:
        self._limit: int = limit
        self._count: int = 0

    def tick(self) -> None:
        self._count += 1
        if self._count > self._limit:
            raise ValueError(
                f"Execution step budget exceeded: more than {self._limit} iterations required."
            )
```

Every iteration across task indexing, dependency edge construction, ready-heap initialization, and Kahn traversal (both node pops and edge relaxations) invokes `budget.tick()`. If `self._count > self._limit`, execution aborts immediately with `ValueError`.

### 4.2 Parameter & Structural Validation

Before graph traversal begins, `compile_execution_plan` performs the following validations in order:

1. **`max_steps` validation (REQ-006)**:
   - Reject if `isinstance(max_steps, bool)` or `not isinstance(max_steps, int)`.
   - Reject if `max_steps < MIN_MAX_STEPS` (`1`) or `max_steps > MAX_MAX_STEPS` (`1_000_000`).
   - Raise a descriptive `ValueError`.
2. **Non-empty `tasks` check (REQ-007)**:
   - If `len(tasks) == 0`, raise `ValueError("tasks must contain at least one TaskSpec.")`.
3. **Task indexing & duplicate `task_id` detection (REQ-008)**:
   - Iterate over `tasks`, calling `budget.tick()` on each item.
   - Store known `task_id`s in `known_ids: set[str]` (or `task_by_id: dict[str, TaskSpec]`).
   - If `task.task_id` is already present, raise `ValueError(f"Duplicate task_id detected: {task.task_id!r}.")`.
   - Initialize `dependents: dict[str, list[str]] = {tid: [] for tid in ...}`, `in_degree: dict[str, int]`, and `depth: dict[str, int]` (all initialized to `1`).

### 4.3 Graph Construction & Dependency Deduplication

For each `task` in `tasks`:
- Call `budget.tick()`.
- Track `seen_deps: set[str] = set()` for the current task (REQ-012).
- For each `dep_id` in `task.depends_on`:
  - Call `budget.tick()`.
  - **Self-loop check (REQ-010)**: If `dep_id == task.task_id`, raise `ValueError(f"Self-loop detected on task {task.task_id!r}.")`.
  - **Missing dependency check (REQ-009)**: If `dep_id not in task_by_id`, raise `ValueError(f"Task {task.task_id!r} depends on unknown task {dep_id!r}.")`.
  - **Deduplication (REQ-012)**: If `dep_id in seen_deps`, skip adding a duplicate edge.
  - Otherwise, add `dep_id` to `seen_deps`, append `task.task_id` to `dependents[dep_id]`, and increment `in_degree[task.task_id]` by `1`.

### 4.4 Lexicographical Kahn Topological Sort & Iterative Critical-Path Depth

1. **Ready Heap Initialization (REQ-013)**:
   - Initialize `ready_heap: list[str] = []`.
   - Iterate over `in_degree.items()`:
     - Call `budget.tick()`.
     - If `deg == 0`, append `tid` to `ready_heap`.
   - Call `heapq.heapify(ready_heap)` to build the min-heap in $O(V)$ time.

2. **Iterative Kahn Traversal & Depth Relaxation (REQ-013, REQ-014, REQ-015)**:
   - Maintain `ordered: list[str] = []` and `max_depth: int = 1`.
   - While `ready_heap` is non-empty:
     - Call `budget.tick()`.
     - Pop the lexicographically smallest ready task: `current = heapq.heappop(ready_heap)`.
     - Append `current` to `ordered`.
     - Update `current_depth = depth[current]` and `if current_depth > max_depth: max_depth = current_depth`.
     - For each `dependent_id` in `dependents[current]`:
       - Call `budget.tick()`.
       - Compute candidate depth: `candidate_depth = current_depth + 1`.
       - Relax critical-path depth: `if candidate_depth > depth[dependent_id]: depth[dependent_id] = candidate_depth`.
       - Decrement `in_degree[dependent_id] -= 1`.
       - If `in_degree[dependent_id] == 0`, push `dependent_id` onto `ready_heap` via `heapq.heappush(ready_heap, dependent_id)`.

   **Correctness of Critical-Path Depth**:
   - Every task starts with `depth[t] = 1`.
   - If a task has no dependencies, it is never relaxed as a dependent, so `depth[t] == 1`. When no task has dependencies, `max_depth == 1` (REQ-014).
   - If a task `t` has dependencies `deps(t)`, every `d in deps(t)` is popped before `t` becomes ready (`in_degree[t] == 0`). During each `d`'s relaxation loop, `depth[t]` is updated to `max(depth[t], depth[d] + 1)`. Therefore, when `t` is popped, `depth[t] == 1 + max_{d in deps(t)} depth(d)` (REQ-015).
   - `max_depth` tracks `max_t depth(t)` across all visited nodes.

3. **Cycle Detection (REQ-011)**:
   - After the heap empties, if `len(ordered) != len(tasks)`:
     - Collect unvisited task IDs (those with `in_degree[tid] > 0`) in sorted order for a deterministic, descriptive diagnostic message.
     - Raise `ValueError(f"Dependency cycle detected involving tasks: {', '.join(blocked)}.")`.

4. **Return Value**:
   - Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

## 5. Error-Handling Matrix

| Requirement | Condition | Exception | Handling Location |
| :--- | :--- | :--- | :--- |
| REQ-001, REQ-002 | `task_id` empty or `> 128` chars | `pydantic.ValidationError` | `TaskSpec` (`contracts.py`) |
| REQ-001, REQ-003 | `len(depends_on) > 128` | `pydantic.ValidationError` | `TaskSpec` (`contracts.py`) |
| REQ-004 | Extra unexpected fields on `TaskSpec` or `ExecutionPlan` | `pydantic.ValidationError` | `ConfigDict(extra="forbid")` (`contracts.py`) |
| REQ-005 | `ExecutionPlan.layer_count < 1` | `pydantic.ValidationError` | `ExecutionPlan` (`contracts.py`) |
| REQ-006 | `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | `ValueError` | `compile_execution_plan` (`planner.py`) |
| REQ-007 | `tasks` is empty `()` | `ValueError` | `compile_execution_plan` (`planner.py`) |
| REQ-008 | Duplicate `task_id` in `tasks` | `ValueError` | Task indexing (`planner.py`) |
| REQ-009 | Dependency references unknown `task_id` | `ValueError` | Edge construction (`planner.py`) |
| REQ-010 | Task depends on itself (`dep_id == task_id`) | `ValueError` | Edge construction (`planner.py`) |
| REQ-011 | Directed cycle of length $\ge 2$ | `ValueError` | Post-Kahn completeness check (`planner.py`) |
| REQ-016 | Total counted loop iterations exceed `max_steps` | `ValueError` | `_StepBudget.tick()` (`planner.py`) |

No broad `except Exception: pass` handlers are used anywhere in the package.

## 6. Complexity & Resource Bounds

Let $V = |\text{tasks}|$ and $E = \sum_{t \in \text{tasks}} |t.\text{depends\_on}|$ (with $E_{\text{unique}} \le E$ unique edges).

- **Time Complexity**: $O((V + E_{\text{unique}}) \log V + E)$ due to min-heap operations (`heappop`/`heappush` at most $V$ times) and linear edge scanning/deduplication.
- **Space Complexity**: $O(V + E_{\text{unique}})$ for adjacency lists, in-degree map, depth map, ready heap, and output tuple.
- **Step Budget**: Total `tick()` invocations are bounded by $4V + E + E_{\text{unique}} \le 4V + 2E$. For a linear chain of $V = 2{,}500$ tasks ($E = 2{,}499$), total ticks are $4(2500) + 2(2499) = 14{,}998$, comfortably within `max_steps=100_000`.
- **Stack Depth**: $O(1)$ call-stack depth (strictly iterative; immune to `RecursionError` on chains exceeding Python's default recursion limit of 1,000).

## 7. Verification & Test Plan (`tests/test_topo_planner.py`)

Unit tests authored with `pytest` will verify:

1. **Contract Validation**:
   - `TaskSpec` accepts boundary lengths (`len(task_id) == 1`, `len(task_id) == 128`, `len(depends_on) == 0`, `len(depends_on) == 128`).
   - `TaskSpec` rejects `task_id=""`, `task_id="x" * 129`, `len(depends_on) == 129`, and unexpected extra fields with `ValidationError`.
   - `ExecutionPlan` rejects `layer_count=0`, negative `layer_count`, and unexpected extra fields with `ValidationError`.
   - Immutability (`frozen=True`) rejects attribute assignment on both models.
2. **Scheduling & Critical-Path Correctness**:
   - Independent tasks (`c`, `a`, `b`) produce `ordered_task_ids=("a", "b", "c")` and `layer_count=1`.
   - Diamond DAG (`a -> b, c -> d`) produces `("a", "b", "c", "d")` and `layer_count=3`.
   - Asymmetric branches (`z`, `a` depends on `z`, `b`) tie-break globally among ready tasks to produce `("b", "z", "a")` and `layer_count=2`.
   - Multi-path DAG (`t1 -> t2 -> t3 -> t4` with shortcut `t1 -> t4`) computes critical-path `layer_count=4`.
   - Duplicate dependencies within a single `TaskSpec` (`depends_on=("a", "a")`) are deduplicated cleanly.
   - Input order invariance: permuting the input `tasks` tuple yields identical `ExecutionPlan`.
3. **Defensive Validation & Error Paths**:
   - Empty `tasks=()` raises `ValueError`.
   - Duplicate `task_id` raises `ValueError`.
   - Unknown dependency raises `ValueError`.
   - Self-loop raises `ValueError`.
   - Multi-node cycle (including cycle plus disconnected acyclic component) raises `ValueError`.
   - Invalid `max_steps` (`0`, `-5`, `1_000_001`, `True`, `False`, `1.5`, `"10"`) raises `ValueError`.
   - Step budget exhaustion (10-node chain with `max_steps=3`) raises `ValueError`.
4. **Iterative Scalability**:
   - Linear chain of 2,500 tasks with `max_steps=100_000` succeeds without `RecursionError` and returns `layer_count == 2500`.

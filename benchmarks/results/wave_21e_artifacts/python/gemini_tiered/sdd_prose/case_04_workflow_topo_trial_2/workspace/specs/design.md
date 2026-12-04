# Design Document: `topo_planner`

## 1. Architectural Overview

`topo_planner` is a deterministic, iterative, bounded-execution topological task planner targeting Python 3.14. Its architecture is separated into two cohesive runtime modules plus a thin package façade and a unit test suite:

| Module | Responsibility |
| --- | --- |
| `src/topo_planner/__init__.py` | Public API façade re-exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` via `__all__`. |
| `src/topo_planner/contracts.py` | Immutable, strict Pydantic v2 data models (`TaskSpec`, `ExecutionPlan`) enforcing field bounds and forbidding unknown fields (`extra="forbid"`). |
| `src/topo_planner/planner.py` | Bounded iterative DAG validation, lexicographical Kahn's topological sort using `heapq`, and iterative critical-path depth (`layer_count`) computation. |
| `tests/test_topo_planner.py` | `pytest` verification suite covering happy paths, tie-breaking, critical-path depth, deduplication, schema validation, error handling, step bounds, and deep chains. |

### Design Principles
- **No recursion (REQ-015)**: All graph construction, topological sorting, and depth calculations are strictly iterative (`O(1)` call-stack depth), supporting deep chains (e.g., 1,500+ nodes) without hitting Python's recursion limit.
- **Deterministic ordering (REQ-011)**: A min-heap (`heapq`) over ready `task_id` strings guarantees the unique lexicographically smallest Kahn topological ordering independent of input order.
- **Bounded execution (REQ-014)**: A lightweight step counter (`_StepBudget`) bounds every loop iteration across all phases against `max_steps`, failing fast with `ValueError` if exceeded.
- **Fail-fast validation (Article IV & V)**: Schema errors raise `pydantic.ValidationError`; domain and graph errors raise descriptive `ValueError` exceptions without swallowing errors.

---

## 2. Exact Public API & Data Contracts

### 2.1 `src/topo_planner/__init__.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

__all__ = [
    "ExecutionPlan",
    "TaskSpec",
    "compile_execution_plan",
]
```

### 2.2 `src/topo_planner/contracts.py`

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

**Contract Invariants**:
- `extra="forbid"` ensures unexpected keyword arguments or JSON keys raise `pydantic.ValidationError` (REQ-003).
- `frozen=True` ensures both input specifications and compiled plans are immutable.
- `TaskSpec.task_id` enforces `1 <= len(task_id) <= 128` (REQ-001).
- `TaskSpec.depends_on` defaults to `()` and enforces `0 <= len(depends_on) <= 128` (REQ-001).
- `ExecutionPlan.layer_count` enforces `layer_count >= 1` (REQ-002).

### 2.3 `src/topo_planner/planner.py`

```python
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

---

## 3. Internal Components & Algorithms

### 3.1 Step-Budget Guard (`_StepBudget`)

To enforce REQ-014 cleanly without scattering mutable counters or risking silent overflows, `planner.py` defines a small, single-responsibility internal helper class:

```python
class _StepBudget:
    __slots__ = ("_limit", "_steps")

    def __init__(self, limit: int) -> None:
        self._limit: int = limit
        self._steps: int = 0

    def tick(self) -> None:
        self._steps += 1
        if self._steps > self._limit:
            raise ValueError(
                f"Execution exceeded max_steps bound of {self._limit}"
            )
```

Every loop iteration in graph construction, edge registration, ready-queue seeding, and Kahn's traversal invokes `budget.tick()`. Because `_StepBudget` checks `self._steps > self._limit` on every tick, execution terminates immediately once the bound is exceeded.

### 3.2 `compile_execution_plan` Algorithm

`compile_execution_plan(tasks, *, max_steps=10_000)` executes six deterministic phases:

#### Phase 1: Parameter & Precondition Validation
1. Validate `max_steps` (REQ-005):
   - Reject if `isinstance(max_steps, bool)` or `not isinstance(max_steps, int)`.
   - Reject if `max_steps < MIN_MAX_STEPS` or `max_steps > MAX_MAX_STEPS`.
   - Raise `ValueError(f"max_steps must be an integer between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps!r}")`.
2. Validate `tasks` is non-empty (REQ-004):
   - If `len(tasks) == 0`, raise `ValueError("tasks must not be empty")`.
3. Initialize `budget = _StepBudget(max_steps)`.

#### Phase 2: Node Registration & Duplicate Detection (REQ-006)
1. Initialize:
   - `task_by_id: dict[str, TaskSpec] = {}`
   - `dependents: dict[str, list[str]] = {}` (maps prerequisite `dep_id` -> dependent `task_id`s)
   - `in_degree: dict[str, int] = {}`
   - `depth: dict[str, int] = {}` (stores critical-path depth for each task, initialized to `1`)
2. Iterate `for task in tasks:`
   - Call `budget.tick()`.
   - If `task.task_id in task_by_id`, raise `ValueError(f"Duplicate task_id: {task.task_id!r}")`.
   - Set `task_by_id[task.task_id] = task`, `dependents[task.task_id] = []`, `in_degree[task.task_id] = 0`, `depth[task.task_id] = 1`.

#### Phase 3: Edge Construction, Validation & Deduplication (REQ-007, REQ-008, REQ-010)
1. Iterate `for task in tasks:`
   - Initialize `seen_deps: set[str] = set()`.
   - Iterate `for dep_id in task.depends_on:`
     - Call `budget.tick()`.
     - If `dep_id == task.task_id`, raise `ValueError(f"Self-loop detected for task_id: {task.task_id!r}")`.
     - If `dep_id not in task_by_id`, raise `ValueError(f"Task {task.task_id!r} depends on unknown task_id: {dep_id!r}")`.
     - If `dep_id in seen_deps`, `continue` (deduplicate repeated edges within a single task so `in_degree` and adjacency lists remain exact).
     - `seen_deps.add(dep_id)`
     - `dependents[dep_id].append(task.task_id)`
     - `in_degree[task.task_id] += 1`

#### Phase 4: Ready-Queue Seeding
1. Initialize `ready_heap: list[str] = []`.
2. Iterate `for task_id, degree in in_degree.items():`
   - Call `budget.tick()`.
   - If `degree == 0`, `ready_heap.append(task_id)`.
3. Call `heapq.heapify(ready_heap)` to build the min-heap in `O(V)` time.

#### Phase 5: Lexicographical Kahn Traversal & Critical-Path Depth (REQ-011, REQ-012, REQ-013)
1. Initialize `ordered: list[str] = []` and `max_depth: int = 1`.
2. Loop `while ready_heap:`
   - Call `budget.tick()`.
   - `current_id = heapq.heappop(ready_heap)` — selects the lexicographically smallest ready task.
   - `ordered.append(current_id)`
   - `current_depth = depth[current_id]`
   - If `current_depth > max_depth`: `max_depth = current_depth`.
   - `candidate_depth = current_depth + 1`
   - Iterate `for dependent_id in dependents[current_id]:`
     - Call `budget.tick()`.
     - If `candidate_depth > depth[dependent_id]`: `depth[dependent_id] = candidate_depth`.
     - `in_degree[dependent_id] -= 1`
     - If `in_degree[dependent_id] == 0`: `heapq.heappush(ready_heap, dependent_id)`.

#### Phase 6: Cycle Verification & Plan Construction (REQ-009)
1. If `len(ordered) != len(task_by_id)`:
   - Identify blocked/cyclic tasks (`sorted(tid for tid, deg in in_degree.items() if deg > 0)`).
   - Raise `ValueError(f"Dependency cycle detected involving tasks: {', '.join(blocked)}")`.
2. Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

### 3.3 Correctness & Complexity Analysis

- **Lexicographical Optimality**: At every step, `ready_heap` contains the exact set of remaining tasks with `in_degree == 0`. Popping the minimum element greedily minimizes the earliest position in `ordered_task_ids`, which is proven to produce the unique lexicographically smallest topological sort.
- **Critical-Path Depth Correctness**: Every root node (no dependencies) starts with `depth = 1`. A non-root node `t` is popped only after all its unique prerequisites `d` have been popped and relaxed edge `d -> t` with `depth[t] = max(depth[t], depth[d] + 1)`. By induction on topological order, when `t` is popped, `depth[t] == 1 + max(depth[d] for d in deps(t))`. Thus `max_depth` equals `max(depth(t) for t in tasks)`, and equals `1` when there are no dependencies.
- **Time Complexity**: `O((V + E) log V)` where `V = len(tasks)` and `E` is the total number of declared dependency entries.
- **Space Complexity**: `O(V + E)`.
- **Call-Stack Depth**: `O(1)` (strictly iterative).
- **Step Budget Accounting**: A valid DAG executes `3V + E_raw + E_unique` ticks (`<= 3V + 2E_raw`). For example, a 1,500-node linear chain (`V=1500, E=1499`) executes `7,498` ticks, well within `max_steps=50_000`; a 5-task graph with `max_steps=3` fails deterministically during Phase 2.

---

## 4. Error Handling Matrix

| Condition | Requirement | Exception Type | Message / Behavior |
| --- | --- | --- | --- |
| `TaskSpec` / `ExecutionPlan` extra field or invalid type/length | REQ-001..003 | `pydantic.ValidationError` | Standard Pydantic v2 validation error (`extra="forbid"`, field bounds). |
| `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | REQ-005 | `ValueError` | Descriptive message including bounds and invalid value. |
| `tasks` is empty (`len(tasks) == 0`) | REQ-004 | `ValueError` | `"tasks must not be empty"`. |
| Duplicate `task_id` in `tasks` | REQ-006 | `ValueError` | Identifies the duplicate `task_id`. |
| `task_id` listed in its own `depends_on` | REQ-007 | `ValueError` | Identifies the self-loop `task_id`. |
| `depends_on` references non-existent `task_id` | REQ-008 | `ValueError` | Identifies the task and the unknown dependency ID. |
| Dependency cycle of length `>= 2` (full or partial graph) | REQ-009 | `ValueError` | Indicates cycle detection and lists remaining blocked task IDs. |
| Loop iterations exceed `max_steps` | REQ-014 | `ValueError` | Indicates `max_steps` bound was exceeded. |

---

## 5. Verification Strategy (`tests/test_topo_planner.py`)

Unit tests will verify every requirement and acceptance scenario using `pytest`:
1. **Ordering & Depth**:
   - Independent tasks (`c`, `a`, `b`) -> `("a", "b", "c")`, `layer_count == 1`.
   - Linear chain (`step1 -> step2 -> step3`) -> `("step1", "step2", "step3")`, `layer_count == 3`.
   - Lexicographical tie-breaking across newly unlocked ready tasks (`b`, `d` ready; `a`, `c` depend on `b`) -> `("b", "a", "c", "d")`, `layer_count == 2`.
   - Asymmetric diamond DAG (`a -> b -> c -> e`, `a -> d -> e`) -> `("a", "b", "c", "d", "e")`, `layer_count == 4`.
   - Duplicate `depends_on` entries on a single task (`depends_on=("a", "a")`) -> deduplicated cleanly with `layer_count == 2`.
2. **Validation & Failure Paths**:
   - Empty `tasks = ()` -> `ValueError`.
   - Duplicate `task_id` -> `ValueError`.
   - Unknown `depends_on` ID -> `ValueError`.
   - Self-loop -> `ValueError`.
   - Multi-node cycle (both full-graph and partial-graph with an acyclic root) -> `ValueError`.
   - Out-of-range `max_steps` (`0`, `-5`, `1_000_001`) and `bool` (`True`, `False`) -> `ValueError`.
   - Step budget exceeded (e.g., 5 tasks with `max_steps=3`) -> `ValueError`.
3. **Scalability & Recursion Safety**:
   - Deep linear chain of 1,500 tasks with `max_steps=50_000` succeeds iteratively with `layer_count == 1500` and exact root-to-leaf order.
4. **Contract Enforcement**:
   - `TaskSpec` rejects empty `task_id`, 129-char `task_id`, 129 `depends_on` entries, and extra fields with `ValidationError`.
   - `ExecutionPlan` rejects `layer_count=0` and extra fields with `ValidationError`.
   - Immutability check (`frozen=True`) raises `ValidationError` on attribute assignment.

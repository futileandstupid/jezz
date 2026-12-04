# Design Document: `topo_planner`

## 1. Overview & Architectural Goals

`topo_planner` is a deterministic, bounded DAG topological execution planner targeting Python 3.14. Given an immutable sequence of `TaskSpec` models, it validates graph integrity and compiles an `ExecutionPlan` containing:

1. `ordered_task_ids`: the unique lexicographically smallest topological ordering produced by min-heap Kahn's algorithm.
2. `layer_count`: the exact critical-path node depth (minimum number of sequential execution layers under unbounded parallelism).

All graph construction, validation, topological sorting, and depth calculations execute strictly iteratively under a caller-bounded `max_steps` iteration budget (`1..1_000_000`) with zero recursion.

---

## 2. Module Architecture & Package Layout

```text
src/
└── topo_planner/
    ├── __init__.py      # Public package re-exports (__all__)
    ├── contracts.py     # Strict Pydantic v2 immutable data models
    └── planner.py       # Validation, bounded graph builder, Kahn min-heap planner
tests/
└── test_topo_planner.py # Unit & edge-case pytest suite
```

### Module Responsibilities

| Module | Responsibility |
| --- | --- |
| `topo_planner.__init__` | Exposes the public API surface (`TaskSpec`, `ExecutionPlan`, `compile_execution_plan`) via `__all__`. |
| `topo_planner.contracts` | Defines immutable, extra-forbidding Pydantic v2 schemas (`TaskSpec`, `ExecutionPlan`) with length and numeric bounds. |
| `topo_planner.planner` | Implements input validation, bounded iteration accounting, DAG construction with dependency deduplication, min-heap Kahn sorting, cycle detection, and iterative critical-path depth calculation. |

---

## 3. Exact Public Types & Function Signatures

### 3.1 `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification of a single DAG task and its upstream dependencies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)


class ExecutionPlan(BaseModel):
    """Immutable compiled topological execution order and critical-path layer count."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

### 3.2 `src/topo_planner/planner.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate a task DAG and compile a deterministic ExecutionPlan."""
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

---

## 4. Internal Design & Algorithms

### 4.1 Constants & Bounded Step Accounting

```python
from typing import Final

_MIN_MAX_STEPS: Final[int] = 1
_MAX_MAX_STEPS: Final[int] = 1_000_000
```

To enforce **REQ-15** cleanly without scattering counter arithmetic across loops, `planner.py` defines a single-responsibility internal helper class `_StepBudget`:

```python
class _StepBudget:
    """Tracks cumulative loop iterations and enforces an upper step bound."""

    __slots__ = ("_limit", "_used")

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._used = 0

    def tick(self) -> None:
        self._used += 1
        if self._used > self._limit:
            raise ValueError(
                f"Execution exceeded max_steps budget of {self._limit}"
            )
```

Every iteration across task indexing, dependency edge construction, initial ready-heap seeding, Kahn node popping, and outgoing edge relaxation calls `budget.tick()`. Whenever cumulative iterations exceed `max_steps`, execution aborts immediately with `ValueError`.

### 4.2 Input Validation Helpers

#### `_validate_max_steps(max_steps: int) -> None`
- Rejects booleans explicitly (`isinstance(max_steps, bool)`) because `bool` is a subclass of `int` in Python.
- Rejects non-`int` values and integers outside `_MIN_MAX_STEPS <= max_steps <= _MAX_MAX_STEPS`.
- Raises `ValueError(f"max_steps must be an integer within {_MIN_MAX_STEPS}..{_MAX_MAX_STEPS}, got {max_steps!r}")`.

#### Non-Empty Input Check
- Immediately after validating `max_steps`, checks `if not tasks:` and raises `ValueError("tasks must not be empty")`.

### 4.3 Graph Construction & Edge Deduplication (`_build_dag`)

Signature:
```python
def _build_dag(
    tasks: tuple[TaskSpec, ...],
    budget: _StepBudget,
) -> tuple[dict[str, list[str]], dict[str, int]]:
```

Algorithm (strictly iterative):
1. **Pass 1 — Index tasks and detect duplicates:**
   - Initialize `known_ids: set[str] = set()`.
   - For each `task` in `tasks`:
     - `budget.tick()`
     - If `task.task_id in known_ids`: raise `ValueError(f"Duplicate task_id detected: {task.task_id!r}")`.
     - Add `task.task_id` to `known_ids`.
   - Initialize:
     - `dependents: dict[str, list[str]] = {task.task_id: [] for task in tasks}` (upstream -> list of downstream tasks)
     - `in_degree: dict[str, int] = {task.task_id: 0 for task in tasks}`
     *(Note: dictionary initialization iterates over `tasks`; either combine into Pass 1 so only one loop runs and is ticked, avoiding untracked hidden loops.)*
   - Combined Pass 1:
     ```python
     dependents: dict[str, list[str]] = {}
     in_degree: dict[str, int] = {}
     for task in tasks:
         budget.tick()
         if task.task_id in in_degree:
             raise ValueError(f"Duplicate task_id detected: {task.task_id!r}")
         dependents[task.task_id] = []
         in_degree[task.task_id] = 0
     ```
2. **Pass 2 — Validate dependencies, deduplicate edges, and build adjacency + in-degrees:**
   - For each `task` in `tasks`:
     - `budget.tick()`
     - Initialize `seen_deps: set[str] = set()` for per-task deduplication (**REQ-12**).
     - For each `dep_id` in `task.depends_on`:
       - `budget.tick()`
       - If `dep_id == task.task_id`: raise `ValueError(f"Self-loop detected on task {task.task_id!r}")` (**REQ-09**).
       - If `dep_id not in in_degree`: raise `ValueError(f"Task {task.task_id!r} depends on unknown task_id {dep_id!r}")` (**REQ-08**).
       - If `dep_id in seen_deps`: `continue` (deduplicate repeated dependency entries on the same task).
       - `seen_deps.add(dep_id)`
       - `dependents[dep_id].append(task.task_id)`
       - `in_degree[task.task_id] += 1`

Checking self-loops before unknown-dependency lookup is equivalent since `task.task_id` is already in `in_degree`, and explicitly surfaces the self-loop diagnostic.

### 4.4 Deterministic Min-Heap Kahn Traversal & Critical-Path Depth (`_run_kahn_plan`)

Signature:
```python
def _run_kahn_plan(
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    budget: _StepBudget,
) -> ExecutionPlan:
```

Algorithm (strictly iterative, using `heapq`):
1. **Seed min-heap & initial depths:**
   - `ready_heap: list[str] = []`
   - `depth: dict[str, int] = {}`
   - For `task_id, degree` in `in_degree.items()`:
     - `budget.tick()`
     - `depth[task_id] = 1`
     - If `degree == 0`:
       - `heapq.heappush(ready_heap, task_id)`
2. **Drain min-heap with incremental critical-path DP:**
   - `ordered: list[str] = []`
   - `max_depth: int = 1`
   - While `ready_heap`:
     - `budget.tick()`
     - `current = heapq.heappop(ready_heap)` (always yields the lexicographically smallest ready `task_id`, **REQ-11**).
     - `ordered.append(current)`
     - `current_depth = depth[current]`
     - If `current_depth > max_depth`:
       - `max_depth = current_depth`
     - For `downstream` in `dependents[current]`:
       - `budget.tick()`
       - `candidate_depth = current_depth + 1`
       - If `candidate_depth > depth[downstream]`:
         - `depth[downstream] = candidate_depth`
       - `in_degree[downstream] -= 1`
       - If `in_degree[downstream] == 0`:
         - `heapq.heappush(ready_heap, downstream)`
3. **Cycle detection (**REQ-10**):**
   - If `len(ordered) != len(in_degree)`:
     - Raise `ValueError("Dependency cycle detected in task graph")`.
4. **Return immutable result:**
   - Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

### 4.5 Correctness Proof Sketch

- **Lexicographical minimality**: At every step, `ready_heap` contains the exact set of all unscheduled tasks whose dependencies have already been scheduled. `heapq.heappop` always selects the lexicographically smallest element from this set, which is the standard greedy invariant for the unique lexicographically smallest topological sort.
- **Critical-path depth**: Every task `t` starts at `depth[t] = 1`. A task `t` is popped only after every `d in deps(t)` has been popped and has updated `depth[t] = max(depth[t], depth[d] + 1)`. Therefore, when `t` is popped, `depth[t] == 1` if `deps(t)` is empty, and `depth[t] == 1 + max_{d in deps(t)} depth[d]` otherwise (**REQ-13**, **REQ-14**).
- **Cycle detection**: In a finite directed graph, Kahn's algorithm visits all `V` nodes if and only if the graph is acyclic. Any cycle of length >= 2 leaves all nodes in the cycle (and their descendants) with positive remaining `in_degree`, so `len(ordered) < V`.
- **Step budget bound**: For a DAG with $V$ vertices and $E$ unique (or raw $E_{\text{raw}}$) dependency entries, total `budget.tick()` calls are:
  $$V \text{ (Pass 1)} + (V + E_{\text{raw}}) \text{ (Pass 2)} + V \text{ (Seed)} + (V + E) \text{ (Kahn)} = 4V + E_{\text{raw}} + E.$$
  - For a 1,500-node linear chain ($V = 1500, E_{\text{raw}} = E = 1499$): $4(1500) + 2(1499) = 8998 \le 20{,}000$.
  - For 10 tasks with `max_steps=5`: aborts during Pass 1 on the 6th task.

### 4.6 Time & Space Complexity

- **Time Complexity**: $O((V + E_{\text{raw}}) + V \log V)$ where $V = |\text{tasks}|$ and $E_{\text{raw}} = \sum |\text{depends\_on}|$.
- **Space Complexity**: $O(V + E)$ for adjacency lists, in-degree map, depth map, min-heap, and output tuple.
- **Stack Space**: $O(1)$ auxiliary call stack (zero recursion).

---

## 5. Error-Handling & Validation Matrix

No exceptions are swallowed anywhere in the package (**REQ-17**).

| Condition | Layer | Exception | Message / Behavior |
| --- | --- | --- | --- |
| `task_id` empty or > 128 chars | `contracts.TaskSpec` | `pydantic.ValidationError` | Field length constraint failure (`min_length=1`, `max_length=128`) |
| `depends_on` > 128 items | `contracts.TaskSpec` | `pydantic.ValidationError` | Field length constraint failure (`max_length=128`) |
| Unexpected/extra field on `TaskSpec` or `ExecutionPlan` | `contracts` | `pydantic.ValidationError` | Forbidden extra input (`extra="forbid"`) |
| `ExecutionPlan.layer_count < 1` | `contracts.ExecutionPlan` | `pydantic.ValidationError` | Numeric bound failure (`ge=1`) |
| Mutation of `TaskSpec` or `ExecutionPlan` | `contracts` | `pydantic.ValidationError` | Frozen model rejection (`frozen=True`) |
| `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | `planner` | `ValueError` | States `max_steps` must be within `1..1_000_000` |
| `tasks` is empty (`len(tasks) == 0`) | `planner` | `ValueError` | States `tasks` must not be empty |
| Duplicate `task_id` | `planner` | `ValueError` | Identifies the duplicate `task_id` |
| Self-loop (`task_id in depends_on`) | `planner` | `ValueError` | Identifies the self-looping `task_id` |
| Unknown `depends_on` target | `planner` | `ValueError` | Identifies the task and unknown dependency ID |
| Cycle of length >= 2 | `planner` | `ValueError` | Indicates a dependency cycle was detected |
| Cumulative iterations > `max_steps` | `planner` | `ValueError` | Indicates `max_steps` budget was exceeded |

---

## 6. Requirement Traceability Matrix

| Requirement | Design Element |
| --- | --- |
| REQ-01 | `contracts.TaskSpec` field definitions & bounds |
| REQ-02 | `contracts.ExecutionPlan` field definitions & `ge=1` |
| REQ-03 | `ConfigDict(extra="forbid", frozen=True)` on both models |
| REQ-04 | Full Python 3.14 explicit type annotations across all modules |
| REQ-05 | `_validate_max_steps` rejecting `bool`, non-`int`, and out-of-range values |
| REQ-06 | Empty `tasks` guard in `compile_execution_plan` |
| REQ-07 | Duplicate `task_id` check in `_build_dag` Pass 1 |
| REQ-08 | Unknown `depends_on` check in `_build_dag` Pass 2 |
| REQ-09 | Self-loop check in `_build_dag` Pass 2 |
| REQ-10 | `len(ordered) != len(in_degree)` cycle check in `_run_kahn_plan` |
| REQ-11 | `heapq` min-heap selection in `_run_kahn_plan` |
| REQ-12 | Per-task `seen_deps: set[str]` deduplication in `_build_dag` Pass 2 |
| REQ-13 | Iterative `depth` DP update during Kahn edge relaxation |
| REQ-14 | Initial `depth[t] = 1` and `max_depth = 1` yielding `layer_count == 1` when no edges exist |
| REQ-15 | `_StepBudget.tick()` invoked on every loop iteration |
| REQ-16 | Strictly iterative loops; zero recursive calls |
| REQ-17 | No `try/except` swallowing anywhere |

---

## 7. Verification & Test Plan (`tests/test_topo_planner.py`)

The `pytest` suite will cover:

1. **Core DAG Ordering & Depth**:
   - Independent tasks -> lexicographical order, `layer_count == 1`.
   - Single task -> single-element tuple, `layer_count == 1`.
   - Diamond DAG -> `("a", "b", "c", "d")`, `layer_count == 3`.
   - Lexicographical tie-breaking where a newly unlocked smaller task preempts a previously ready larger task (`("b", "a", "z")`, `layer_count == 2`).
   - Asymmetric DAG -> exact critical-path depth `layer_count == 4` and dependency-order invariant.
   - Duplicate `depends_on` entries on a single task -> deduplicated cleanly.
2. **Validation & Error Paths**:
   - Empty `tasks = ()` -> `ValueError`.
   - Duplicate `task_id` -> `ValueError` mentioning duplicate ID.
   - Unknown `depends_on` -> `ValueError` mentioning missing ID.
   - Self-loop -> `ValueError` mentioning self-looping task ID.
   - Multi-node cycle (2-node and 3-node, plus cycle with acyclic upstream node) -> `ValueError` mentioning cycle.
   - Out-of-range `max_steps` (`0`, `-5`, `1_000_001`) and boolean `max_steps` (`True`, `False`) -> `ValueError`.
   - Exceeding `max_steps` budget (e.g., 10 tasks with `max_steps=5`) -> `ValueError`.
3. **Scalability & Non-Recursion**:
   - Deep linear chain of 1,500 tasks with `max_steps=20_000` -> succeeds without `RecursionError`, returns `layer_count == 1500` and exact chain order.
4. **Pydantic Contract Enforcement**:
   - `TaskSpec` rejects empty `task_id`, 129-char `task_id`, 129-element `depends_on`, extra fields, and attribute mutation.
   - `ExecutionPlan` rejects `layer_count=0`, extra fields, and attribute mutation.

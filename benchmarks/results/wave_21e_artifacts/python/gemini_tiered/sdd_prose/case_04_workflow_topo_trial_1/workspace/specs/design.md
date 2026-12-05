# Design Document: `topo_planner` Deterministic Topological Execution Planner

## 1. Architecture & Module Overview

The `topo_planner` package implements a deterministic, iterative, bounded-execution topological task planner targeting Python 3.14. Responsibilities are split cleanly across two production modules and one test module:

```text
src/
  topo_planner/
    __init__.py        # Optional public re-exports (TaskSpec, ExecutionPlan, compile_execution_plan)
    contracts.py       # Strict Pydantic v2 data models (TaskSpec, ExecutionPlan)
    planner.py         # Graph validation, bounded-step accounting, iterative Kahn + critical-path compiler
tests/
  test_topo_planner.py # pytest unit and edge-case test suite
```

### Module Dependency Graph

```text
planner.py  --->  contracts.py  --->  pydantic
    |
    +---------->  heapq (stdlib)
```

### Architectural Principles
- **Strict Boundary Validation**: All external inputs pass through frozen Pydantic models (`extra="forbid"`) and explicit upfront parameter checks.
- **Determinism**: A min-heap (`heapq`) over `str` task IDs guarantees the unique lexicographically smallest valid Kahn topological ordering regardless of input tuple order.
- **Iterative Execution Only**: Both topological sorting and critical-path depth (`layer_count`) are computed iteratively with $O(1)$ call-stack depth (zero recursion).
- **Bounded Execution**: A single monotonic step counter enforces `max_steps` across all loops in graph construction and Kahn traversal.
- **Integer-Only Arithmetic**: All counters, in-degrees, step budgets, and depths use exact Python `int` values (no `float`).
- **Explicit Fault Handling**: Every invalid state raises a descriptive `ValueError` (or Pydantic `ValidationError` for model contracts); exceptions are never silently swallowed.

---

## 2. Exact Public Data Contracts (`src/topo_planner/contracts.py`)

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

### Contract Invariants
- `TaskSpec.task_id`: Required non-empty `str` with length `1 <= len(task_id) <= 128` (REQ-001).
- `TaskSpec.depends_on`: Optional `tuple[str, ...]`, defaults to `()`, length `0 <= len(depends_on) <= 128` (REQ-002).
- `ExecutionPlan.ordered_task_ids`: Immutable `tuple[str, ...]` of scheduled task IDs in execution order (REQ-003).
- `ExecutionPlan.layer_count`: Integer critical-path node depth constrained to `>= 1` (REQ-003).
- `ConfigDict(extra="forbid", frozen=True)`: Rejects any unexpected field with `pydantic.ValidationError` (REQ-004) and makes instances immutable.

---

## 3. Public API & Internal Decomposition (`src/topo_planner/planner.py`)

### Exact Public Signature

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    ...
```

### Constants & Cohesive Internal Helpers
To maintain single responsibility and clean control flow without bloating classes or using long `if/elif` chains, `planner.py` defines module-level bounds and small private helpers:

- `_MIN_MAX_STEPS: int = 1`
- `_MAX_MAX_STEPS: int = 1_000_000`
- `_validate_max_steps(max_steps: int) -> int`: Validates that `max_steps` is an `int`, is not a `bool`, and satisfies `1 <= max_steps <= 1_000_000` (REQ-005).
- `_StepCounter`: A lightweight, single-responsibility internal class (or `@dataclass(slots=True)`) holding `limit: int` and `count: int = 0` with one method `tick() -> None` that increments `count` and immediately raises `ValueError` if `count > limit` (REQ-014).
- `_build_dependency_graph(tasks: tuple[TaskSpec, ...], budget: _StepCounter) -> tuple[dict[str, list[str]], dict[str, int]]`: Validates task uniqueness, self-loops, and dependency existence, deduplicates edges per task, and returns `(dependents, in_degree)`.
- `_run_lexicographical_kahn(dependents: dict[str, list[str]], in_degree: dict[str, int], total_tasks: int, budget: _StepCounter) -> tuple[tuple[str, ...], int]`: Runs iterative min-heap Kahn's algorithm with inline critical-path depth propagation, detects cycles, and returns `(ordered_task_ids, layer_count)`.

---

## 4. Algorithms & Data Structures

### 4.1 Parameter & Precondition Validation
1. Validate `max_steps` via `_validate_max_steps(max_steps)`:
   - Reject `isinstance(max_steps, bool)` (since `bool` subclasses `int` in Python) or `not isinstance(max_steps, int)`.
   - Reject `max_steps < 1` or `max_steps > 1_000_000`.
2. Reject empty input: `if len(tasks) == 0: raise ValueError("tasks must not be empty")` (REQ-006).
3. Instantiate `budget = _StepCounter(limit=max_steps)`.

### 4.2 Phase 1 — Node Registration & Duplicate Detection
1. Initialize `dependents: dict[str, list[str]] = {}` and `in_degree: dict[str, int] = {}`.
2. Iterate over `task` in `tasks`:
   - Call `budget.tick()`.
   - If `task.task_id in in_degree`: raise `ValueError(f"Duplicate task_id: {task.task_id!r}")` (REQ-007).
   - Set `in_degree[task.task_id] = 0` and `dependents[task.task_id] = []`.

### 4.3 Phase 2 — Edge Validation, Deduplication & Adjacency Construction
1. Iterate over `task` in `tasks`:
   - Call `budget.tick()`.
   - Initialize `seen_deps: set[str] = set()` to deduplicate repeated dependencies on the same task (REQ-011).
   - Iterate over `dep_id` in `task.depends_on`:
     - Call `budget.tick()`.
     - If `dep_id == task.task_id`: raise `ValueError(f"Self-loop detected on task_id: {task.task_id!r}")` (REQ-008).
     - If `dep_id not in in_degree`: raise `ValueError(f"Task {task.task_id!r} references unknown dependency: {dep_id!r}")` (REQ-009).
     - If `dep_id in seen_deps`: `continue` (edge already recorded; avoids double-counting `in_degree` and duplicate adjacency entries).
     - `seen_deps.add(dep_id)`.
     - `dependents[dep_id].append(task.task_id)`.
     - `in_degree[task.task_id] += 1`.

### 4.4 Phase 3 — Iterative Min-Heap Kahn Traversal & Critical-Path Depth
1. Initialize `depth: dict[str, int] = {}` and `ready: list[str] = []`.
2. For `task_id, deg` in `in_degree.items()`:
   - Call `budget.tick()`.
   - Set `depth[task_id] = 1` (base depth for tasks with no dependencies).
   - If `deg == 0`: `ready.append(task_id)`.
3. Call `heapq.heapify(ready)`.
4. Initialize `ordered: list[str] = []` and `max_depth: int = 1`.
5. While `ready` is non-empty:
   - Call `budget.tick()`.
   - `current = heapq.heappop(ready)` — always selects the lexicographically smallest currently ready `task_id` (REQ-012).
   - `ordered.append(current)`.
   - `current_depth = depth[current]`.
   - If `current_depth > max_depth`: `max_depth = current_depth`.
   - For `dependent` in `dependents[current]`:
     - Call `budget.tick()`.
     - `candidate_depth = current_depth + 1`.
     - If `candidate_depth > depth[dependent]`: `depth[dependent] = candidate_depth` (REQ-013).
     - `in_degree[dependent] -= 1`.
     - If `in_degree[dependent] == 0`: `heapq.heappush(ready, dependent)`.

### 4.5 Phase 4 — Cycle Detection & Plan Assembly
1. If `len(ordered) != total_tasks`:
   - Identify remaining unscheduled nodes (`sorted(tid for tid, deg in in_degree.items() if deg > 0)`).
   - Raise `ValueError(f"Dependency cycle detected involving tasks: {remaining}")` (REQ-010).
2. Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

### 4.6 Correctness & Complexity Analysis
- **Lexicographical Optimality**: At every step of Kahn's algorithm, `ready` contains the exact set of unscheduled tasks whose dependencies are all already scheduled. Popping the minimum string from `ready` via `heapq.heappop` yields the unique lexicographically smallest valid topological ordering (including cases where popping a node unlocks a smaller `task_id` than nodes already waiting in the heap).
- **Critical-Path Depth Accuracy**: Because every dependency `d` of `t` is popped strictly before `t` becomes ready, all edges `d -> t` relax `depth[t] = max(depth[t], depth[d] + 1)` before `t` is popped. Thus when `t` is popped, `depth[t]` equals `1` if `deps(t)` is empty, and `1 + max_{d in deps(t)} depth(d)` otherwise. `max_depth` equals `max_{t in tasks} depth(t)`.
- **Time Complexity**: $O((V + E_{\text{raw}}) + (V + E) \log V)$, where $V = |\text{tasks}|$, $E_{\text{raw}} = \sum |\text{depends\_on}|$, and $E$ is the number of deduplicated edges.
- **Space Complexity**: $O(V + E)$ for `dependents`, `in_degree`, `depth`, `ready`, and `ordered`.
- **Stack Depth**: $O(1)$ (strictly iterative; safely handles deep chains such as 2,000+ nodes).
- **Step Budget Accounting**: For a 2,000-node linear chain ($V = 2000, E = 1999$), total ticks across all phases are $V + (V + E) + V + (V + E) = 4V + 2E = 11{,}998$, well within `max_steps=100_000`, while small budgets (e.g., 5 tasks with `max_steps=2`) fail immediately.

---

## 5. Error-Handling Behavior Matrix

| Condition | Requirement | Exception Type | Detection Stage | Message Detail |
| :--- | :--- | :--- | :--- | :--- |
| `TaskSpec.task_id` empty or `> 128` chars | REQ-001 | `pydantic.ValidationError` | Model instantiation | Pydantic length constraint error |
| `TaskSpec.depends_on` length `> 128` | REQ-002 | `pydantic.ValidationError` | Model instantiation | Pydantic length constraint error |
| `ExecutionPlan.layer_count < 1` | REQ-003 | `pydantic.ValidationError` | Model instantiation | Pydantic `ge=1` constraint error |
| Unexpected field on `TaskSpec` or `ExecutionPlan` | REQ-004 | `pydantic.ValidationError` | Model instantiation | Extra inputs are not permitted |
| `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | REQ-005 | `ValueError` | `_validate_max_steps` | States invalid `max_steps` value and allowed range `[1, 1_000_000]` |
| `tasks` is empty (`len(tasks) == 0`) | REQ-006 | `ValueError` | `compile_execution_plan` | States `tasks` must not be empty |
| Duplicate `task_id` across `tasks` | REQ-007 | `ValueError` | Phase 1 | Identifies the duplicate `task_id` |
| `dep_id == task.task_id` (self-loop) | REQ-008 | `ValueError` | Phase 2 | Identifies the self-referencing `task_id` |
| `dep_id` not present in `tasks` | REQ-009 | `ValueError` | Phase 2 | Identifies both referencing `task_id` and unknown `dep_id` |
| Directed cycle of length `>= 2` | REQ-010 | `ValueError` | Phase 4 | Indicates cycle detected and lists remaining blocked task IDs |
| Loop iterations exceed `max_steps` | REQ-014 | `ValueError` | `_StepCounter.tick` | States `max_steps` limit was exceeded |

---

## 6. Verification & Test Plan (`tests/test_topo_planner.py`)

Unit tests authored with `pytest` will verify all requirements and acceptance scenarios:
1. **Data Contract Validation**:
   - Valid `TaskSpec` (default `depends_on == ()`, boundary lengths `1` and `128`) and `ExecutionPlan` (`layer_count >= 1`).
   - Immutability (`frozen=True`) raises `ValidationError` on attribute mutation.
   - Rejection (`ValidationError`) for empty `task_id`, 129-char `task_id`, 129-element `depends_on`, `layer_count == 0`, and unexpected fields on both models.
2. **Ordering & Critical-Path Accuracy**:
   - Independent tasks (`charlie`, `alpha`, `bravo`) -> `("alpha", "bravo", "charlie")`, `layer_count == 1`.
   - Single task with no dependencies -> `layer_count == 1`.
   - Diamond DAG (`a -> b`, `a -> c`, `b, c -> d`) -> `("a", "b", "c", "d")`, `layer_count == 3`.
   - Tie-breaking where popping `m` unlocks `a` before waiting `z` -> `("m", "a", "z")`, `layer_count == 2`.
   - Asymmetric DAG with unequal branch lengths verifying `layer_count` tracks the longest path.
   - Duplicate dependency entries (`depends_on=("a", "a")`) deduplicated cleanly -> `("a", "b")`, `layer_count == 2`.
3. **Graph Integrity & Input Guardrails**:
   - Empty `tasks=()` -> `ValueError`.
   - Duplicate `task_id` -> `ValueError` naming the duplicate ID.
   - Unknown dependency -> `ValueError` naming the unknown ID.
   - Self-loop -> `ValueError`.
   - 2-node cycle (`a <-> b`), 3-node cycle, and disconnected graph containing an acyclic component plus a cyclic component -> `ValueError`.
4. **Bounded Execution & Deep Graphs**:
   - Invalid `max_steps` (`0`, `-5`, `1_000_001`, `True`, `False`) -> `ValueError`.
   - Exceeding `max_steps` (e.g., 5 tasks with `max_steps=2`) -> `ValueError`.
   - Deep 2,000-node linear chain (`t0000 -> ... -> t1999`) with `max_steps=100_000` -> succeeds without `RecursionError` and returns `layer_count == 2000`.

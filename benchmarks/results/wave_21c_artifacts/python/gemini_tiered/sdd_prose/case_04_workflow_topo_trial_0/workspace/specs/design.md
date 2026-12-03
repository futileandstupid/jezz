# Design Document: `topo_planner`

## 1. Architectural Overview

`topo_planner` is a lightweight, deterministic, non-recursive topological task-planning library targeting **Python 3.14** and **Pydantic v2**. It separates strict immutable data contracts from graph validation and compilation logic across three focused modules:

```text
src/topo_planner/
├── __init__.py    # Public package facade re-exporting TaskSpec, ExecutionPlan, compile_execution_plan
├── contracts.py   # Frozen, extra-forbidding Pydantic v2 data models (TaskSpec, ExecutionPlan)
└── planner.py     # Validation, bounded step-accounting, Kahn min-heap sort, and iterative critical-path depth
tests/
└── test_topo_planner.py  # Pytest unit test suite covering REQ-001..REQ-015 and all acceptance scenarios
```

### Design Principles

- **Specification Primacy**: All module paths, model names, field names, defaults, bounds, and function signatures match `spec.md` verbatim.
- **Zero Recursion**: Both topological sorting and critical-path depth computation run strictly iteratively, guaranteeing safe execution on deep chains (e.g., `2,000+` nodes) without risking `RecursionError`.
- **Deterministic Tie-Breaking**: Ready tasks (in-degree `0`) are maintained in a binary min-heap (`heapq`) keyed by `task_id: str`, producing the unique lexicographically smallest Kahn ordering regardless of input order.
- **Bounded Execution**: Every loop iteration across graph construction, heap initialization, and Kahn traversal decrements/increments a shared explicit step counter and aborts immediately with `ValueError` once `steps > max_steps`.
- **Fail-Fast Validation**: Strict contract constraints (`extra="forbid"`, `frozen=True`, field length/range bounds) and explicit domain checks raise `ValidationError` or descriptive `ValueError` exceptions with no silent error suppression.

---

## 2. Module & Public API Specifications

### 2.1 `src/topo_planner/contracts.py`

Defines immutable, strict Pydantic v2 models enforcing **REQ-001** through **REQ-004**.

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification of a single task and its prerequisite task IDs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)


class ExecutionPlan(BaseModel):
    """Compiled deterministic execution plan and critical-path layer count."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

**Contract Guarantees**:
- `extra="forbid"` rejects any unexpected keyword/JSON fields with `pydantic.ValidationError` (**REQ-003**).
- `frozen=True` prevents post-construction mutation, ensuring tasks and compiled plans are hashable/immutable value objects.
- `task_id` enforces `1 <= len(task_id) <= 128` (**REQ-001**, **REQ-004**).
- `depends_on` defaults to `()` and enforces `0 <= len(depends_on) <= 128` (**REQ-001**, **REQ-004**).
- `layer_count` enforces `layer_count >= 1` (**REQ-002**).

---

### 2.2 `src/topo_planner/planner.py`

Defines the public compilation entrypoint and private cohesive helpers.

#### Constants

```python
MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000
DEFAULT_MAX_STEPS: int = 10_000
```

#### Public Function Signature

```python
def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    ...
```

#### Internal Step Budget Helper

To keep step-budget enforcement uniform and readable across all loops without duplicating guard logic:

```python
class _StepBudget:
    """Tracks loop iterations and aborts with ValueError if max_steps is exceeded."""

    __slots__ = ("_limit", "_used")

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._used = 0

    def tick(self) -> None:
        self._used += 1
        if self._used > self._limit:
            raise ValueError(
                f"Execution aborted: loop iterations exceeded max_steps limit ({self._limit})."
            )
```

---

### 2.3 `src/topo_planner/__init__.py`

Re-exports the public surface area cleanly:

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

## 3. Algorithms & Control Flow

`compile_execution_plan(tasks, *, max_steps=10_000)` executes in six sequential, strictly iterative phases:

### Phase 1: Input & Parameter Validation (**REQ-005**, **REQ-006**)
1. Validate `max_steps`:
   - Reject `bool` explicitly (`isinstance(max_steps, bool)`), because `bool` is a subclass of `int` in Python.
   - Reject non-`int` values (`not isinstance(max_steps, int)`).
   - Reject out-of-range values (`max_steps < 1 or max_steps > 1_000_000`).
   - Raise `ValueError` with a descriptive message.
2. Validate `tasks`:
   - If `len(tasks) == 0`, raise `ValueError("tasks must contain at least one TaskSpec.")`.
3. Initialize `budget = _StepBudget(max_steps)`.

### Phase 2: Node Registration & Duplicate Detection (**REQ-007**, **REQ-014**)
Initialize graph structures:
- `in_degree: dict[str, int] = {}`
- `dependents: dict[str, list[str]] = {}`
- `depth: dict[str, int] = {}`

Iterate over each `task` in `tasks`:
1. Call `budget.tick()`.
2. If `task.task_id in in_degree`, raise `ValueError(f"Duplicate task_id detected: {task.task_id!r}.")`.
3. Set `in_degree[task.task_id] = 0`, `dependents[task.task_id] = []`, and `depth[task.task_id] = 1`.

### Phase 3: Dependency Validation, Deduplication & Adjacency Construction (**REQ-008**, **REQ-009**, **REQ-010**, **REQ-014**)
Iterate over each `task` in `tasks`:
1. Call `budget.tick()`.
2. Initialize a per-task `seen_deps: set[str] = set()`.
3. For each `dep_id` in `task.depends_on`:
   - Call `budget.tick()`.
   - **Self-loop check**: If `dep_id == task.task_id`, raise `ValueError(f"Self-loop detected: task {task.task_id!r} cannot depend on itself.")`.
   - **Unknown dependency check**: If `dep_id not in in_degree`, raise `ValueError(f"Unknown dependency {dep_id!r} referenced by task {task.task_id!r}.")`.
   - **Edge deduplication**: If `dep_id in seen_deps`, skip (`continue`) so duplicate dependency listings do not inflate `in_degree` or duplicate adjacency entries.
   - Record `seen_deps.add(dep_id)`, append `task.task_id` to `dependents[dep_id]`, and increment `in_degree[task.task_id] += 1`.

### Phase 4: Min-Heap Initialization (**REQ-011**, **REQ-014**)
Initialize `ready_heap: list[str] = []`.
Iterate over `task_id, degree` in `in_degree.items()`:
1. Call `budget.tick()`.
2. If `degree == 0`, append `task_id` to `ready_heap`.
Call `heapq.heapify(ready_heap)`.

### Phase 5: Kahn's Min-Heap Traversal & Iterative Critical-Path Depth (**REQ-011**, **REQ-013**, **REQ-014**, **REQ-015**)
Initialize `ordered: list[str] = []` and `max_depth: int = 1`.

While `ready_heap` is non-empty:
1. Call `budget.tick()`.
2. `current = heapq.heappop(ready_heap)` (guaranteed lexicographically smallest ready `task_id`).
3. `ordered.append(current)`.
4. `current_depth = depth[current]`.
5. If `current_depth > max_depth`: `max_depth = current_depth`.
6. For each `dependent_id` in `dependents[current]`:
   - Call `budget.tick()`.
   - Compute `candidate_depth = current_depth + 1`.
   - If `candidate_depth > depth[dependent_id]`: `depth[dependent_id] = candidate_depth`.
   - Decrement `in_degree[dependent_id] -= 1`.
   - If `in_degree[dependent_id] == 0`: `heapq.heappush(ready_heap, dependent_id)`.

**Correctness of Critical-Path Depth**:
- Every task `t` starts with `depth[t] = 1`.
- A task `t` is popped from `ready_heap` only after all of its unique prerequisites `d in deps(t)` have been processed.
- Each prerequisite `d` relaxes `depth[t] = max(depth[t], depth[d] + 1)`.
- Therefore, when `t` is popped, `depth[t]` equals `1` if `deps(t)` is empty, and `1 + max(depth[d] for d in deps(t))` otherwise.
- `max_depth` tracks `max(depth[t] for t in tasks)` across all processed tasks.

### Phase 6: Cycle Detection & Plan Construction (**REQ-012**)
1. If `len(ordered) != len(tasks)`:
   - At least one cycle prevented remaining tasks from reaching `in_degree == 0`.
   - Raise `ValueError("Cycle detected in task dependency graph.")`.
2. Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

---

## 4. Complexity & Step-Budget Analysis

Let $V = \text{len}(tasks)$ and $E = \sum_{t \in tasks} \text{len}(t.\text{depends\_on})$, with $E' \le E$ unique directed edges.

- **Time Complexity**: $O((V + E) + V \log V)$ — graph validation and edge relaxation are linear in $V + E$, and each vertex is pushed and popped from the min-heap at most once.
- **Space Complexity**: $O(V + E')$ for `in_degree`, `dependents`, `depth`, `ready_heap`, and `ordered`.
- **Step Count Upper Bound**:
  - Phase 2: $V$ ticks
  - Phase 3: $V + E$ ticks
  - Phase 4: $V$ ticks
  - Phase 5: $V + E'$ ticks
  - Total ticks for a valid DAG: $4V + E + E'$.
  - For the acceptance scenario of a 2,000-node linear chain ($V = 2000, E = E' = 1999$), total ticks $= 8000 + 3998 = 11,998$, comfortably within `max_steps=50_000`.
  - For a 20-task DAG with `max_steps=5`, execution aborts deterministically during Phase 2 on tick 6.

---

## 5. Error Handling Matrix

| Condition | Requirement | Exception | Message Content |
| :--- | :--- | :--- | :--- |
| Extra/unexpected field on `TaskSpec` or `ExecutionPlan` | REQ-003 | `pydantic.ValidationError` | Standard Pydantic `extra_forbidden` error |
| `task_id` empty or `> 128` chars; `depends_on` `> 128` items | REQ-004 | `pydantic.ValidationError` | Standard Pydantic length bound error |
| `ExecutionPlan.layer_count < 1` | REQ-002 | `pydantic.ValidationError` | Standard Pydantic `greater_than_equal` error |
| `max_steps` is `bool`, non-`int`, `< 1`, or `> 1_000_000` | REQ-005 | `ValueError` | Describes invalid `max_steps` type or bounds `[1, 1_000_000]` |
| `tasks` is empty (`()`) | REQ-006 | `ValueError` | States `tasks` must not be empty |
| Duplicate `task_id` in `tasks` | REQ-007 | `ValueError` | Identifies the duplicate `task_id` |
| `dep_id == task.task_id` (self-loop) | REQ-008 | `ValueError` | Identifies the self-looping `task_id` |
| `dep_id` not in defined `task_id`s | REQ-009 | `ValueError` | Identifies both the referencing `task_id` and unknown `dep_id` |
| Directed cycle of length $\ge 2$ | REQ-012 | `ValueError` | Indicates a cycle was detected in the dependency graph |
| Loop ticks exceed `max_steps` | REQ-014 | `ValueError` | Indicates `max_steps` limit was exceeded and includes the limit |

---

## 6. Verification Strategy (`tests/test_topo_planner.py`)

The `pytest` suite will cover:
1. **Contract validation**: `TaskSpec` and `ExecutionPlan` valid defaults, immutability (`frozen=True`), `extra="forbid"`, `task_id` length boundaries (`0`, `1`, `128`, `129`), `depends_on` length boundaries (`0`, `128`, `129`), and `layer_count` boundary (`0` rejected, `1` accepted).
2. **Ordering & determinism**: Independent tasks, diamond DAG, lexicographical tie-breaking when newly unlocked tasks sort earlier than already-ready tasks, and invariance under permutations of input `tasks`.
3. **Critical-path depth**: Single-layer graphs (`layer_count == 1`), balanced diamonds, uneven parallel branches (`root -> short -> sink` vs `root -> mid1 -> mid2 -> sink`), and multi-component disconnected DAGs.
4. **Dependency deduplication**: Repeated valid dependencies on the same task (`depends_on=("a", "a")`).
5. **Graph integrity errors**: Empty tuple, duplicate `task_id`, unknown dependency, self-loop, 2-node cycle, and 3-node cycle with an acyclic prefix.
6. **Step-budget & non-recursive execution**: `max_steps` validation (`0`, `-1`, `1_000_001`, `True`, `False`, `10.5`), aborting mid-execution on a small `max_steps`, and a 2,000-node linear chain succeeding with `layer_count == 2000` and no `RecursionError`.

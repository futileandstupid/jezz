# Architectural Design: `topo_planner`

## 1. Module Architecture & Package Layout

The `topo_planner` package targets **Python 3.14** and separates immutable data contracts from the planning engine to maintain strict cohesion and clear module boundaries.

```
src/
└── topo_planner/
    ├── __init__.py       # Re-exports TaskSpec, ExecutionPlan, compile_execution_plan
    ├── contracts.py      # Pydantic v2 frozen data models (TaskSpec, ExecutionPlan)
    └── planner.py        # Validation, bounded graph construction, Kahn min-heap planner
tests/
└── test_topo_planner.py  # pytest suite covering normal flows, determinism, depth, and errors
```

### Module Responsibilities
- **`src/topo_planner/contracts.py`**: Defines strict, immutable Pydantic v2 models (`TaskSpec`, `ExecutionPlan`) with `extra="forbid"` and `frozen=True` so invalid shapes, unexpected fields, or out-of-range lengths fail immediately at model construction time.
- **`src/topo_planner/planner.py`**: Implements `compile_execution_plan` and small focused private helpers (`_validate_max_steps`, `_consume_step`) to validate runtime invariants, construct a deduplicated adjacency graph, execute iterative Kahn topological sorting with a min-heap, compute exact integer critical-path depth, and enforce the `max_steps` execution guard.
- **`src/topo_planner/__init__.py`**: Exposes the public package surface (`TaskSpec`, `ExecutionPlan`, `compile_execution_plan`) via `__all__`.
- **`tests/test_topo_planner.py`**: Verifies all requirements (`REQ-001` through `REQ-015`) and acceptance scenarios using `pytest`.

---

## 2. Exact Public Types & Function Signatures

### `src/topo_planner/contracts.py`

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

### `src/topo_planner/planner.py`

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

### `src/topo_planner/__init__.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec
from topo_planner.planner import compile_execution_plan

__all__ = ["ExecutionPlan", "TaskSpec", "compile_execution_plan"]
```

---

## 3. Algorithms & Data Flow

`compile_execution_plan` executes in five strictly iterative phases with zero recursion.

### Phase 1: Input & Parameter Validation
1. **Validate `max_steps` (`REQ-005`)**:
   - Reject `bool` explicitly (`isinstance(max_steps, bool)`), non-`int` values (`not isinstance(max_steps, int)`), and out-of-range integers (`max_steps < 1` or `max_steps > 1_000_000`).
   - Raise a descriptive `ValueError`.
2. **Validate non-empty `tasks` (`REQ-006`)**:
   - If `len(tasks) == 0`, raise `ValueError("tasks must contain at least one TaskSpec")`.

### Phase 2: Task Registration & Duplicate Detection
Maintain a step counter `steps: int = 0`. Every loop iteration in Phases 2, 3, and 4 calls:

```python
def _consume_step(steps: int, max_steps: int) -> int:
    steps += 1
    if steps > max_steps:
        raise ValueError(f"Execution exceeded max_steps limit ({max_steps})")
    return steps
```

Iterate over `tasks`:
1. Increment and check `steps` against `max_steps`.
2. Check if `task.task_id` is already in `known_ids: set[str]`. If so, raise `ValueError(f"Duplicate task_id: {task.task_id!r}")` (`REQ-007`).
3. Add `task.task_id` to `known_ids`, initialize:
   - `dependents[task.task_id] = []` (outgoing edges `dep -> task`)
   - `in_degree[task.task_id] = 0`
   - `depth[task.task_id] = 1` (base critical-path depth for root tasks)

### Phase 3: Graph Construction & Edge Deduplication
Iterate over each `task` in `tasks`:
1. Create `seen_deps: set[str] = set()` to deduplicate repeated dependencies for this task (`REQ-010`).
2. Iterate over each `dep_id` in `task.depends_on`:
   - Increment and check `steps` against `max_steps` (`REQ-015`).
   - If `dep_id == task.task_id`, raise `ValueError(f"Self-loop detected for task_id: {task.task_id!r}")` (`REQ-008`).
   - If `dep_id not in known_ids`, raise `ValueError(f"Unknown dependency {dep_id!r} referenced by task {task.task_id!r}")` (`REQ-009`).
   - If `dep_id in seen_deps`, skip adding a duplicate edge (`REQ-010`).
   - Otherwise, add `dep_id` to `seen_deps`, append `task.task_id` to `dependents[dep_id]`, and increment `in_degree[task.task_id] += 1`.

### Phase 4: Iterative Kahn Min-Heap Traversal & Critical-Path Depth
1. **Initialize Ready Min-Heap (`REQ-011`)**:
   - Build `ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]` and call `heapq.heapify(ready_heap)`.
   - Initialize `ordered: list[str] = []` and `layer_count: int = 1`.
2. **Process Ready Queue Iteratively (`REQ-011`, `REQ-012`, `REQ-013`, `REQ-015`)**:
   - While `ready_heap` is non-empty:
     - Increment and check `steps` against `max_steps`.
     - `current_id = heapq.heappop(ready_heap)` (guarantees the lexicographically smallest ready `task_id` is selected next).
     - `ordered.append(current_id)`.
     - `current_depth = depth[current_id]`.
     - If `current_depth > layer_count`: `layer_count = current_depth`.
     - For each `next_id` in `dependents[current_id]`:
       - Increment and check `steps` against `max_steps`.
       - `candidate_depth = current_depth + 1` (exact integer arithmetic).
       - If `candidate_depth > depth[next_id]`: `depth[next_id] = candidate_depth`.
       - `in_degree[next_id] -= 1`.
       - If `in_degree[next_id] == 0`: `heapq.heappush(ready_heap, next_id)`.

#### Correctness of Critical-Path Depth
- Every task with `in_degree == 0` starts with `depth[t] = 1`.
- A task `v` is never popped from `ready_heap` until every dependency `u` of `v` has been popped and has relaxed `depth[v] = max(depth[v], depth[u] + 1)`.
- Therefore, when `v` is popped, `depth[v]` is strictly equal to `1 + max_{u in deps(v)} depth(u)`, and `layer_count = max_t depth(t)`.
- Because the traversal uses an explicit `heapq` priority queue and loops, stack depth is `O(1)` regardless of DAG depth (e.g., 2,000+ chained tasks).

### Phase 5: Cycle Detection & Plan Construction
1. **Detect Cycles (`REQ-014`)**:
   - If `len(ordered) != len(tasks)`, one or more nodes remained with `in_degree > 0` due to a directed cycle.
   - Collect unresolved task IDs in sorted order and raise `ValueError(f"Cycle detected in task dependencies; unresolved tasks: {', '.join(unresolved)}")`.
2. **Construct `ExecutionPlan`**:
   - Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)`.

---

## 4. Complexity & Step-Budget Analysis

Let `V = len(tasks)` and `E_raw = sum(len(t.depends_on) for t in tasks)`, `E <= E_raw` be the number of unique directed edges.

- **Time Complexity**: `O((V + E) log V + E_raw)` due to min-heap operations (`heappush`/`heappop`) over `V` nodes and linear passes over edges.
- **Space Complexity**: `O(V + E)` for `known_ids`, `dependents`, `in_degree`, `depth`, `ready_heap`, and `ordered`.
- **Step Budget Accounting**:
  - Phase 2 (task registration): `V` steps
  - Phase 3 (dependency inspection): `E_raw` steps
  - Phase 4 (node pops + edge relaxations): `V + E` steps
  - Total steps: `2V + E_raw + E`.
  - For a 2,000-task linear chain (`V = 2000`, `E_raw = E = 1999`), total steps = `7,998 <= 20,000`, well within the acceptance budget while still aborting a 10-task chain when `max_steps = 5`.

---

## 5. Error-Handling & Requirements Traceability Matrix

| Requirement | Condition | Exception / Behavior |
| :--- | :--- | :--- |
| `REQ-001`, `REQ-002` | Valid `TaskSpec` / `ExecutionPlan` construction | Frozen Pydantic v2 models created with validated field types |
| `REQ-003` | Extra/unexpected keyword fields passed to `TaskSpec` or `ExecutionPlan` | `pydantic.ValidationError` (`extra="forbid"`) |
| `REQ-004` | `len(task_id) < 1` or `> 128`, or `len(depends_on) > 128` | `pydantic.ValidationError` |
| `REQ-005` | `max_steps < 1`, `max_steps > 1_000_000`, `bool`, or non-`int` | `ValueError` |
| `REQ-006` | `tasks == ()` | `ValueError` |
| `REQ-007` | Duplicate `task_id` across `tasks` | `ValueError` naming the duplicate `task_id` |
| `REQ-008` | `task.task_id in task.depends_on` | `ValueError` indicating a self-loop |
| `REQ-009` | Dependency ID not present in `tasks` | `ValueError` naming the unknown dependency ID |
| `REQ-010` | Repeated dependency ID in a single task's `depends_on` | Deduplicated to a single edge; exact `in_degree` and `layer_count` |
| `REQ-011` | Multiple tasks ready simultaneously | Lexicographically smallest `task_id` popped via `heapq` |
| `REQ-012` | Critical-path depth | Exact integer `max(depth)` with `depth = 1` for roots |
| `REQ-013` | Deep linear chain (e.g., 2,000 tasks) | Iterative execution; no `RecursionError` |
| `REQ-014` | Multi-node directed cycle (2-cycle, 3-cycle, partial cycle) | `ValueError` indicating a cycle |
| `REQ-015` | Iteration count exceeds `max_steps` | Immediate abort with `ValueError` indicating `max_steps` exceeded |

---

## 6. Verification Strategy (`tests/test_topo_planner.py`)

Unit tests in `tests/test_topo_planner.py` will cover:
1. **Contract validation (`REQ-001`..`REQ-004`)**:
   - Valid `TaskSpec` and `ExecutionPlan` creation and immutability (`frozen=True`).
   - Rejection of empty `task_id`, 129-char `task_id`, 129-item `depends_on`, `layer_count < 1`, and extra fields on both models.
2. **Ordering & determinism (`REQ-011`)**:
   - Single task, independent tasks in arbitrary input orders producing identical lexicographical output, diamond DAG tie-breaking, and uneven parallel branches.
3. **Critical-path depth & deduplication (`REQ-010`, `REQ-012`)**:
   - Uneven branch depths yielding max path length (`4` vs `3`).
   - Duplicate dependencies within a single task not inflating `in_degree` or `layer_count`.
4. **Iterative scalability (`REQ-013`)**:
   - 2,000-node linear chain succeeding with `max_steps=20_000` and returning `layer_count == 2000`.
5. **Error & boundary handling (`REQ-005`..`REQ-009`, `REQ-014`, `REQ-015`)**:
   - Empty tasks, duplicate `task_id`, unknown dependency, self-loop, 3-node cycle, partial cycle attached to a valid root.
   - `max_steps` validation for `0`, `-5`, `1_000_001`, `True`, `False`, `10.5`, and step-limit overflow on a 10-task chain with `max_steps=5`.

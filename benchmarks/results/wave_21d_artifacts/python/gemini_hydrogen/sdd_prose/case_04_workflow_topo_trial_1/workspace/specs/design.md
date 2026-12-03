# design.md
# Architecture & Design: `topo_planner`

## 1. Overview

`topo_planner` is a deterministic, bounded topological execution planner for directed acyclic task graphs (DAGs) targeting Python 3.14. It validates `TaskSpec` inputs and graph invariants, computes the unique lexicographically smallest Kahn topological ordering using a min-heap, and calculates the critical-path node depth (`layer_count`) iteratively in a single topological pass without recursion.

---

## 2. Module Architecture & Layout

```text
src/topo_planner/
├── __init__.py      # Public package re-exports (TaskSpec, ExecutionPlan, compile_execution_plan)
├── contracts.py     # Pydantic v2 immutable data contracts (TaskSpec, ExecutionPlan)
└── planner.py       # Graph validation, bounded Kahn ordering, iterative critical-path depth
tests/
└── test_topo_planner.py  # Pytest unit tests covering all EARS requirements & acceptance scenarios
```

### Module Responsibilities

| Module | Responsibility |
| :--- | :--- |
| `topo_planner.contracts` | Defines strict, immutable Pydantic `BaseModel` schemas (`TaskSpec`, `ExecutionPlan`) with `extra="forbid"` and field length/value constraints. |
| `topo_planner.planner` | Implements `compile_execution_plan` and cohesive private helpers for parameter/graph validation, dependency deduplication, bounded min-heap Kahn sorting, and iterative depth computation. |
| `topo_planner.__init__` | Re-exports `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan` via `__all__` for ergonomic imports. |

---

## 3. Exact Public Definitions & Data Contracts

### 3.1 `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)


class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

**Contract Invariants:**
- `extra="forbid"` on both models rejects any unexpected fields with `pydantic.ValidationError` (REQ-3).
- `frozen=True` ensures immutability and hashability of specifications and plans.
- `TaskSpec.task_id` enforces `1 <= len(task_id) <= 128` (REQ-1).
- `TaskSpec.depends_on` enforces `len(depends_on) <= 128` (REQ-2).
- `ExecutionPlan.layer_count` enforces `layer_count >= 1`.

### 3.2 `src/topo_planner/planner.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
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

## 4. Algorithms & Internal Design

`compile_execution_plan` executes in three sequential, cohesive phases. Private helper functions keep each phase focused and shallow.

### Phase 1: Input & Parameter Validation (`_validate_inputs`)

1. **Step Bound Check (REQ-4):**
   - Reject `max_steps` if `isinstance(max_steps, bool)` or `max_steps < 1` or `max_steps > 1_000_000` with a descriptive `ValueError`.
2. **Non-Empty Task Tuple Check (REQ-5):**
   - Reject `tasks` if `len(tasks) == 0` with `ValueError("tasks must not be empty")`.

### Phase 2: Graph Construction & Integrity Validation (`_build_graph`)

1. **Task Indexing & Duplicate Detection (REQ-6):**
   - Iterate over `tasks` to populate `task_ids: set[str]`.
   - If `task.task_id` is already in `task_ids`, raise `ValueError(f"Duplicate task_id: {task.task_id!r}")`.
2. **Adjacency, In-Degree, & Edge Validation (REQ-7, REQ-8, REQ-11):**
   - Initialize:
     - `dependents: dict[str, list[str]] = {t.task_id: [] for t in tasks}`
     - `dedup_deps: dict[str, tuple[str, ...]] = {}`
     - `in_degree: dict[str, int] = {}`
   - For each `task` in `tasks`:
     - Deduplicate `task.depends_on` deterministically using `tuple(dict.fromkeys(task.depends_on))`.
     - For each `dep_id` in the deduplicated dependencies:
       - If `dep_id == task.task_id`: raise `ValueError(f"Self-loop detected on task {task.task_id!r}")` (REQ-8).
       - If `dep_id not in task_ids`: raise `ValueError(f"Task {task.task_id!r} depends on unknown task {dep_id!r}")` (REQ-7).
       - Append `task.task_id` to `dependents[dep_id]`.
     - Store `dedup_deps[task.task_id] = unique_deps` and `in_degree[task.task_id] = len(unique_deps)` (REQ-11).

### Phase 3: Bounded Lexicographically Smallest Kahn Sort & Iterative Depth (`_run_kahn_schedule`)

1. **Min-Heap Initialization (REQ-10):**
   - Collect all `task_id`s where `in_degree[task_id] == 0` into `ready_heap: list[str]`.
   - Call `heapq.heapify(ready_heap)`.
2. **Bounded Iterative Traversal (REQ-10, REQ-12, REQ-13, REQ-14):**
   - Initialize `ordered: list[str] = []`, `depths: dict[str, int] = {}`, and `steps: int = 0`.
   - `while ready_heap:`
     - `steps += 1`
     - If `steps > max_steps`: raise `ValueError(f"Execution planning exceeded max_steps={max_steps}")` (REQ-14).
     - `current = heapq.heappop(ready_heap)` (always yields the lexicographically smallest ready `task_id`).
     - `ordered.append(current)`
     - Compute node depth iteratively using already-computed upstream depths (guaranteed present because `current` is popped after all its dependencies):
       ```python
       deps = dedup_deps[current]
       depths[current] = 1 if not deps else 1 + max(depths[d] for d in deps)
       ```
     - For each `dependent` in `dependents[current]`:
       - `in_degree[dependent] -= 1`
       - If `in_degree[dependent] == 0`:
         - `heapq.heappush(ready_heap, dependent)`
3. **Cycle Detection (REQ-9):**
   - After the loop terminates, if `len(ordered) != len(tasks)`:
     - Some nodes never reached `in_degree == 0`, proving a cycle of length >= 2 exists.
     - Raise `ValueError("Dependency cycle detected in task graph")`.
4. **Plan Assembly (REQ-12, REQ-13):**
   - `layer_count = max(depths.values())` (guaranteed `>= 1` because `tasks` is non-empty; equals `1` when there are no dependency edges).
   - Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)`.

### Complexity Analysis

Let $V = |\text{tasks}|$ and $E = \sum_{t \in \text{tasks}} |\text{dedup\_deps}(t)|$.
- **Time Complexity:** $O((V + E) \log V)$ due to min-heap `heappush` and `heappop` operations across $V$ vertices and $E$ edges.
- **Space Complexity:** $O(V + E)$ for adjacency lists, deduplicated dependency tuples, in-degree map, heap, and depth map.
- **Stack Depth:** $O(1)$ (strictly iterative; no recursion).

---

## 5. Error-Handling Behavior

| Condition | Requirement | Exception Type | Behavior |
| :--- | :--- | :--- | :--- |
| `TaskSpec.task_id` length `< 1` or `> 128` | REQ-1 | `pydantic.ValidationError` | Rejected at model instantiation. |
| `TaskSpec.depends_on` length `> 128` | REQ-2 | `pydantic.ValidationError` | Rejected at model instantiation. |
| Unexpected extra fields on `TaskSpec` or `ExecutionPlan` | REQ-3 | `pydantic.ValidationError` | Rejected via `ConfigDict(extra="forbid")`. |
| `max_steps < 1`, `max_steps > 1_000_000`, or `bool` | REQ-4 | `ValueError` | Fail-fast before graph construction. |
| `tasks` is empty (`len(tasks) == 0`) | REQ-5 | `ValueError` | Fail-fast before graph construction. |
| Duplicate `task_id` in `tasks` | REQ-6 | `ValueError` | Raised during task indexing with offending `task_id`. |
| `depends_on` references unknown `task_id` | REQ-7 | `ValueError` | Raised during edge validation with task and missing dependency IDs. |
| `depends_on` references own `task_id` | REQ-8 | `ValueError` | Raised during edge validation identifying self-loop task. |
| Cycle of length `>= 2` in graph | REQ-9 | `ValueError` | Raised after Kahn loop when `len(ordered) < len(tasks)`. |
| Loop iterations exceed `max_steps` | REQ-14 | `ValueError` | Aborts immediately inside Kahn loop when `steps > max_steps`. |

---

## 6. Verification Plan (`tests/test_topo_planner.py`)

Unit tests in `tests/test_topo_planner.py` will verify:
1. **Contract Validation:** `ValidationError` on empty/overlong `task_id`, `> 128` `depends_on` entries, and extra fields on `TaskSpec`/`ExecutionPlan`.
2. **Normal DAGs:** Single task (`layer_count=1`), disconnected tasks (`layer_count=1`, lexicographical order), lexicographical tie-breaking (`a, c, b, d`, `layer_count=3`), diamond DAG (`start, left, right, join`, `layer_count=4`), and duplicate `depends_on` entries deduplicated (`a, b`, `layer_count=2`).
3. **Integrity & Cycle Errors:** Empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, 2-node cycle, and 3-node cycle.
4. **Bounded Execution:** `max_steps=0`, `max_steps=1_000_001`, `max_steps=True` (bool), and a valid 5-task DAG with `max_steps=3` raising `ValueError`; plus deep linear chain (e.g., 2,000 tasks) succeeding iteratively without `RecursionError`.

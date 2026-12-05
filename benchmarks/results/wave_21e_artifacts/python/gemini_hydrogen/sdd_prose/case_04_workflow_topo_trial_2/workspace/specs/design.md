# Design: `topo_planner`

## 1. Architecture & Module Layout

The `topo_planner` package implements deterministic topological execution planning for directed acyclic task graphs (DAGs) in Python 3.14. All validation, graph construction, cycle detection, lexicographical ordering, and critical-path depth calculation are performed iteratively with bounded execution.

### Package Structure

- `src/topo_planner/__init__.py` — Re-exports the public API (`ExecutionPlan`, `TaskSpec`, `compile_execution_plan`).
- `src/topo_planner/contracts.py` — Immutable Pydantic v2 data models (`TaskSpec`, `ExecutionPlan`) enforcing structural constraints and rejecting unexpected fields.
- `src/topo_planner/planner.py` — Core planning engine implementing `compile_execution_plan` and cohesive private helper functions for validation, graph construction, and bounded Kahn topological sorting.
- `tests/test_topo_planner.py` — Comprehensive `pytest` suite covering all acceptance scenarios, boundary conditions, and error paths.

---

## 2. Public API & Data Contracts

### `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification of a single task and its upstream dependencies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)


class ExecutionPlan(BaseModel):
    """Compiled deterministic execution order and critical-path depth."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

- **`extra="forbid"`**: Rejects any unexpected fields during instantiation or JSON deserialization (Article IV).
- **`frozen=True`**: Guarantees immutability of task specifications and compiled plans.

### `src/topo_planner/planner.py`

```python
from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_MAX_STEPS: int = 1
_MAX_MAX_STEPS: int = 1_000_000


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

__all__ = [
    "ExecutionPlan",
    "TaskSpec",
    "compile_execution_plan",
]
```

---

## 3. Algorithms & Internal Design

To keep `compile_execution_plan` concise and single-purpose (Article VI), the compilation pipeline is decomposed into cohesive stages:

### Stage 1: Input Guardrails (`_validate_inputs`)
1. Validate `max_steps`: if `max_steps < 1` or `max_steps > 1_000_000`, raise `ValueError` with the invalid value and allowed range.
2. Validate `tasks`: if `len(tasks) == 0`, raise `ValueError("tasks must not be empty")`.

### Stage 2: Graph Construction & Integrity Validation (`_build_graph`)
1. **Duplicate `task_id` detection**:
   - Iterate over `tasks` and build `task_ids: set[str]` (or `dict[str, TaskSpec]`).
   - If `task.task_id` is already present, raise `ValueError(f"Duplicate task_id: {task.task_id!r}")`.
2. **Dependency validation & deduplication**:
   - Initialize `deps_by_task: dict[str, tuple[str, ...]]`, `dependents: dict[str, list[str]]`, and `in_degree: dict[str, int]`.
   - For each `task` in `tasks`:
     - Deduplicate `task.depends_on` using `dict.fromkeys(task.depends_on)` (preserving deterministic order while removing duplicates).
     - For each `dep_id` in the deduplicated dependencies:
       - **Self-loop check**: if `dep_id == task.task_id`, raise `ValueError(f"Self-loop detected on task_id: {task.task_id!r}")`.
       - **Unknown dependency check**: if `dep_id not in defined_ids`, raise `ValueError(f"Unknown dependency {dep_id!r} referenced by task {task.task_id!r}")`.
       - Append `task.task_id` to `dependents[dep_id]`.
     - Set `deps_by_task[task.task_id] = unique_deps` and `in_degree[task.task_id] = len(unique_deps)`.

### Stage 3: Bounded Lexicographical Kahn Sort & Iterative Depth (`_run_kahn_sort`)
1. **Initialize ready min-heap**:
   - `ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]`
   - `heapq.heapify(ready_heap)` — guarantees $O(V)$ heap initialization and $O(\log V)$ extraction of the lexicographically smallest ready `task_id`.
2. **Iterative traversal**:
   - Initialize `ordered: list[str] = []`, `depth: dict[str, int] = {}`, `max_depth: int = 0`, and `steps: int = 0`.
   - While `ready_heap` is non-empty:
     - Increment `steps += 1`.
     - If `steps > max_steps`, raise `ValueError(f"Execution planning exceeded max_steps ({max_steps})")`.
     - `current = heapq.heappop(ready_heap)`
     - `ordered.append(current)`
     - Compute node depth iteratively:
       - `upstream = deps_by_task[current]`
       - `node_depth = 1 if not upstream else 1 + max(depth[d] for d in upstream)`
       - `depth[current] = node_depth`
       - `if node_depth > max_depth: max_depth = node_depth`
     - Relax outgoing edges:
       - For each `downstream` in `dependents[current]`:
         - `in_degree[downstream] -= 1`
         - If `in_degree[downstream] == 0`:
           - `heapq.heappush(ready_heap, downstream)`
3. **Cycle detection**:
   - After the heap empties, if `len(ordered) != len(in_degree)`:
     - Collect remaining nodes with `in_degree[tid] > 0` for diagnostic context.
     - Raise `ValueError("Cycle detected in task dependency graph")`.
4. Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)`.

### Complexity Analysis
- **Time Complexity**: $O((V + E) \log V)$, where $V = |\text{tasks}|$ and $E \le 128 V$ is the number of unique dependency edges.
- **Space Complexity**: $O(V + E)$ for adjacency structures, in-degree tracking, depth map, and min-heap. Call stack depth is $O(1)$ (strictly iterative, immune to `RecursionError` on deep chains such as $V = 1500$).

---

## 4. Error Handling Matrix

| Condition | Exception | Message / Behavior |
| :--- | :--- | :--- |
| Unexpected field on `TaskSpec` / `ExecutionPlan` | `pydantic.ValidationError` (`ValueError`) | Pydantic `extra="forbid"` error |
| `task_id` length outside `1..128` | `pydantic.ValidationError` (`ValueError`) | Pydantic field constraint error |
| `depends_on` length `> 128` | `pydantic.ValidationError` (`ValueError`) | Pydantic field constraint error |
| `max_steps < 1` or `max_steps > 1_000_000` | `ValueError` | Descriptive bounds error |
| `tasks` is empty (`len(tasks) == 0`) | `ValueError` | Descriptive empty-input error |
| Duplicate `task_id` in `tasks` | `ValueError` | Identifies the duplicate `task_id` |
| Self-dependency (`dep == task_id`) | `ValueError` | Identifies the self-loop `task_id` |
| Unknown `dep_id` in `depends_on` | `ValueError` | Identifies unknown dependency and referencing task |
| `steps > max_steps` during Kahn loop | `ValueError` | Indicates `max_steps` limit was exceeded |
| Cycle of length $\ge 2$ (`len(ordered) < len(tasks)`) | `ValueError` | Indicates a cycle was detected |

---

## 5. Verification Strategy (`tests/test_topo_planner.py`)

Unit tests using `pytest` will verify:
1. **Contract validation**: `TaskSpec` and `ExecutionPlan` immutability (`frozen=True`), `extra="forbid"`, and field length constraints.
2. **Input guardrails**: Empty `tasks`, `max_steps=0`, `max_steps=1_000_001`, and valid boundary values `max_steps=1` and `max_steps=1_000_000`.
3. **Graph integrity**: Duplicate `task_id`, unknown `depends_on`, self-loop, 2-node cycle, and 3-node cycle.
4. **Ordering & depth**:
   - Single independent task (`layer_count == 1`).
   - Multiple independent tasks emitting lexicographical order (`("a", "b", "c")`, `layer_count == 1`).
   - Diamond DAG (`("a", "b", "c", "d")`, `layer_count == 3`).
   - Duplicate `depends_on` entries deduplicated so in-degree remains exact.
5. **Bounded & iterative execution**:
   - 5-task chain with `max_steps=3` raises `ValueError`.
   - 1,500-task linear chain with `max_steps=10_000` succeeds with `layer_count == 1500` and no `RecursionError`.

# Design: `topo_planner`

## 1. Architecture & Module Responsibilities

`topo_planner` is organized as a focused two-module package under `src/topo_planner/` with a dedicated `pytest` suite under `tests/`:

- `src/topo_planner/__init__.py`: Package marker (optionally re-exporting `TaskSpec`, `ExecutionPlan`, and `compile_execution_plan`).
- `src/topo_planner/contracts.py`: Defines immutable, strict-schema Pydantic v2 data models (`TaskSpec`, `ExecutionPlan`) with field-level constraints and rejection of unexpected extra fields.
- `src/topo_planner/planner.py`: Implements graph validation, bounded-step execution, deterministic lexicographically smallest Kahn topological sorting, and iterative critical-path depth calculation via `compile_execution_plan`.
- `tests/test_topo_planner.py`: Unit tests covering normal DAGs, lexicographic tie-breaking, critical-path depth, contract validation, cycle/self-loop/unknown-dependency/duplicate-ID rejection, `max_steps` bounds and enforcement, and deep-graph recursion safety.

## 2. Public Types & Function Signatures

Target runtime: **Python 3.14**, **Pydantic v2**.

### 2.1 `src/topo_planner/contracts.py`

```python
from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification of a single task node and its prerequisite IDs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)


class ExecutionPlan(BaseModel):
    """Compiled deterministic topological execution plan and critical-path depth."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)
```

**Design notes:**
- `extra="forbid"` ensures any unexpected JSON/dict or keyword fields raise `pydantic.ValidationError` (which is a subclass of `ValueError` in Pydantic v2), satisfying **REQ-1** and Constitution Article IV.
- `frozen=True` guarantees immutability of plan inputs and outputs.
- `Field(min_length=1, max_length=128)` on `task_id` and `Field(max_length=128)` on `depends_on` enforce length bounds at instantiation time.

### 2.2 `src/topo_planner/planner.py`

```python
import heapq
from collections import defaultdict

from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate task DAG and compile a deterministic Kahn execution plan."""
```

## 3. Algorithms & Data Flow

`compile_execution_plan` executes in four sequential stages, using cohesive private helpers (`_validate_inputs`, `_build_graph`) to keep control flow shallow and readable.

### Stage 1: Input & Bound Validation
1. Verify `MIN_MAX_STEPS <= max_steps <= MAX_MAX_STEPS` (`1 <= max_steps <= 1_000_000`). If violated, raise `ValueError` (**REQ-3**).
2. Verify `len(tasks) > 0`. If `tasks` is empty, raise `ValueError` (**REQ-2**).

### Stage 2: Graph Construction & Structural Validation
1. **Duplicate ID check (REQ-4):**
   Iterate over `tasks` and populate `task_map: dict[str, TaskSpec]`. If `task.task_id` already exists in `task_map`, raise `ValueError(f"Duplicate task_id: {task.task_id!r}")`.
2. **Adjacency & In-Degree Construction (REQ-5, REQ-6):**
   Initialize:
   - `in_degree: dict[str, int] = {tid: 0 for tid in task_map}`
   - `dependents: dict[str, list[str]] = defaultdict(list)`
   - `unique_deps: dict[str, tuple[str, ...]] = {}`

   For each `task` in `tasks`:
   - Deduplicate `task.depends_on` while preserving order via `tuple(dict.fromkeys(task.depends_on))` so repeated dependency entries on the same task do not inflate `in_degree`.
   - For each `dep_id` in `deps`:
     - If `dep_id == task.task_id`: raise `ValueError(f"Self-loop detected on task {task.task_id!r}")` (**REQ-6**).
     - If `dep_id not in task_map`: raise `ValueError(f"Task {task.task_id!r} depends on unknown task {dep_id!r}")` (**REQ-5**).
     - Append `task.task_id` to `dependents[dep_id]` and increment `in_degree[task.task_id]` by `1`.
   - Store `unique_deps[task.task_id] = deps`.

### Stage 3: Bounded Lexicographically Smallest Kahn's Algorithm & Iterative Depth
1. Initialize a min-heap `ready_heap: list[str]` with all `tid` where `in_degree[tid] == 0`, then call `heapq.heapify(ready_heap)`.
2. Initialize:
   - `ordered: list[str] = []`
   - `depths: dict[str, int] = {}`
   - `steps: int = 0`
3. Loop `while ready_heap:`:
   - Increment `steps += 1`.
   - If `steps > max_steps`: raise `ValueError(f"Compilation exceeded max_steps limit ({max_steps})")` (**REQ-8**).
   - Pop `current = heapq.heappop(ready_heap)` (always the lexicographically smallest ready `task_id`, **REQ-9**).
   - Append `current` to `ordered`.
   - Compute critical-path depth iteratively (**REQ-10**):
     ```python
     deps = unique_deps[current]
     depths[current] = 1 if not deps else 1 + max(depths[d] for d in deps)
     ```
     Because `current` is popped only after all `d in deps` have been popped, `depths[d]` is guaranteed to be populated without recursion.
   - For each `dep_tid` in `dependents[current]`:
     - `in_degree[dep_tid] -= 1`
     - If `in_degree[dep_tid] == 0`:
       - `heapq.heappush(ready_heap, dep_tid)`

### Stage 4: Cycle Detection & Plan Assembly
1. If `len(ordered) != len(task_map)`: at least one strongly connected component / cycle of length $\ge 2$ prevented nodes from reaching `in_degree == 0`. Raise `ValueError("Cycle detected in task dependency graph")` (**REQ-7**).
2. Compute `layer_count = max(depths.values())` (safe because `tasks` is non-empty).
3. Return `ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)`.

## 4. Error Handling & Requirement Mapping

| Requirement | Condition | Exception & Behavior |
| :--- | :--- | :--- |
| **REQ-1** | Invalid `task_id` length, `depends_on` length > 128, or extra fields | `pydantic.ValidationError` (subclass of `ValueError`) on `TaskSpec` instantiation |
| **REQ-2** | `tasks == ()` | `ValueError("tasks must not be empty")` |
| **REQ-3** | `max_steps < 1` or `max_steps > 1_000_000` | `ValueError("max_steps must be between 1 and 1_000_000")` |
| **REQ-4** | Duplicate `task_id` in `tasks` | `ValueError` naming the duplicate `task_id` |
| **REQ-5** | `dep_id` not in `task_map` | `ValueError` naming the task and unknown dependency |
| **REQ-6** | `dep_id == task.task_id` | `ValueError` naming the self-looping `task_id` |
| **REQ-7** | `len(ordered) < len(task_map)` after Kahn loop | `ValueError` indicating a dependency cycle |
| **REQ-8** | `steps > max_steps` during Kahn loop | `ValueError` indicating `max_steps` was exceeded |
| **REQ-9** | Valid DAG within `max_steps` | Min-heap guarantees unique lexicographically smallest Kahn order |
| **REQ-10** | Valid DAG | Iterative topological DP computes exact `layer_count` without recursion |

## 5. Complexity & Non-Functional Guarantees

- **Time Complexity:** $O(V + E + V \log V)$ where $V = |\text{tasks}|$ and $E = \sum |\text{depends\_on}|$.
- **Space Complexity:** $O(V + E)$ for `task_map`, `dependents`, `unique_deps`, `in_degree`, `depths`, and `ready_heap`.
- **Recursion Safety:** Zero recursive calls; a 2,500+ node linear chain executes in $O(V)$ stack space without `RecursionError`.
- **Determinism:** Min-heap ordering over `str` keys makes `ordered_task_ids` independent of input tuple ordering.

## 6. Verification Plan (`tests/test_topo_planner.py`)

Unit tests using `pytest` will verify:
1. Single dependency-free task (`layer_count == 1`).
2. Lexicographically smallest tie-breaking in Kahn's algorithm (including input-order permutation invariance).
3. Diamond DAG critical-path depth (`layer_count == 3`) and duplicate dependency entries within a single `TaskSpec`.
4. `TaskSpec` validation errors (`task_id` empty or > 128 chars, `depends_on` > 128 items, unexpected extra fields).
5. `compile_execution_plan` `ValueError` on empty `tasks`, duplicate `task_id`, unknown dependency, self-loop, and multi-node cycles (2-node and 3-node).
6. `max_steps` lower/upper bound rejection (`0`, `1_000_001`) and mid-traversal abort (`5` tasks with `max_steps=3`).
7. Deep linear chain of `2,500` tasks completing with `layer_count == 2500` and no `RecursionError`.

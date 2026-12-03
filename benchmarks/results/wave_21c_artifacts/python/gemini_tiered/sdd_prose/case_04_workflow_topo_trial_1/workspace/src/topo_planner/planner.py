import heapq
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
    """Compile a deterministic lexicographically smallest ExecutionPlan from a task DAG."""
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise ValueError(
            f"max_steps must be an integer between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps!r}"
        )
    if max_steps < MIN_MAX_STEPS or max_steps > MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps}"
        )

    if len(tasks) == 0:
        raise ValueError("tasks must not be empty")

    steps = 0

    def _consume_step() -> None:
        nonlocal steps
        steps += 1
        if steps > max_steps:
            raise ValueError(f"Execution exceeded max_steps limit of {max_steps}")

    # Pass 1: Index tasks and detect duplicate task IDs.
    known_ids: set[str] = set()
    in_degree: dict[str, int] = {}
    dependents: dict[str, list[str]] = {}
    depth: dict[str, int] = {}

    for task in tasks:
        _consume_step()
        if task.task_id in known_ids:
            raise ValueError(f"Duplicate task_id detected: {task.task_id!r}")
        known_ids.add(task.task_id)
        in_degree[task.task_id] = 0
        dependents[task.task_id] = []
        depth[task.task_id] = 1

    # Pass 2: Validate dependencies, deduplicate edges, and build adjacency graph.
    for task in tasks:
        seen_deps: set[str] = set()
        for dep_id in task.depends_on:
            _consume_step()
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected for task_id: {task.task_id!r}")
            if dep_id not in known_ids:
                raise ValueError(
                    f"Unknown dependency {dep_id!r} referenced by task {task.task_id!r}"
                )
            if dep_id in seen_deps:
                continue
            seen_deps.add(dep_id)
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    # Pass 3: Initialize min-heap of zero in-degree tasks.
    ready_heap: list[str] = []
    for task_id, deg in in_degree.items():
        _consume_step()
        if deg == 0:
            heapq.heappush(ready_heap, task_id)

    # Pass 4: Iterative min-heap Kahn sort and critical-path depth propagation.
    ordered: list[str] = []
    layer_count: int = 1

    while ready_heap:
        _consume_step()
        current_id = heapq.heappop(ready_heap)
        ordered.append(current_id)
        current_depth = depth[current_id]
        if current_depth > layer_count:
            layer_count = current_depth
        for dependent_id in dependents[current_id]:
            _consume_step()
            candidate_depth = current_depth + 1
            if candidate_depth > depth[dependent_id]:
                depth[dependent_id] = candidate_depth
            in_degree[dependent_id] -= 1
            if in_degree[dependent_id] == 0:
                heapq.heappush(ready_heap, dependent_id)

    if len(ordered) != len(known_ids):
        blocked = sorted(tid for tid, deg in in_degree.items() if deg > 0)
        raise ValueError(
            f"Dependency cycle detected involving tasks: {', '.join(blocked)}"
        )

    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)

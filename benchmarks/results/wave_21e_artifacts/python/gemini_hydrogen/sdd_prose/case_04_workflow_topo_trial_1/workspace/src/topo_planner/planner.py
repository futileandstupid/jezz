"""Bounded topological planner using lexicographical Kahn sorting."""

import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_STEPS: int = 1
_MAX_STEPS_LIMIT: int = 1_000_000


def _consume_step(steps: int, max_steps: int) -> int:
    """Increment step counter and raise ValueError if max_steps is exceeded."""
    next_steps = steps + 1
    if next_steps > max_steps:
        raise ValueError(f"Execution step budget exceeded: max_steps={max_steps}")
    return next_steps


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    """Validate top-level planner arguments before allocating graph state."""
    if max_steps < _MIN_STEPS or max_steps > _MAX_STEPS_LIMIT:
        raise ValueError(
            f"max_steps must be between {_MIN_STEPS} and {_MAX_STEPS_LIMIT}, got {max_steps}"
        )
    if not tasks:
        raise ValueError("tasks must not be empty")


def _build_graph(
    tasks: tuple[TaskSpec, ...],
    max_steps: int,
    steps: int,
) -> tuple[
    dict[str, tuple[str, ...]],
    dict[str, list[str]],
    dict[str, int],
    int,
]:
    """Validate task IDs/dependencies and construct deduplicated adjacency structures."""
    known_ids: set[str] = set()
    for task in tasks:
        steps = _consume_step(steps, max_steps)
        if task.task_id in known_ids:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        known_ids.add(task.task_id)

    deps_by_task: dict[str, tuple[str, ...]] = {}
    dependents: dict[str, list[str]] = {t.task_id: [] for t in tasks}
    in_degree: dict[str, int] = {t.task_id: 0 for t in tasks}

    for task in tasks:
        unique_deps = tuple(dict.fromkeys(task.depends_on))
        for dep in unique_deps:
            steps = _consume_step(steps, max_steps)
            if dep == task.task_id:
                raise ValueError(f"Self-loop detected on task_id: {task.task_id!r}")
            if dep not in known_ids:
                raise ValueError(
                    f"Task {task.task_id!r} depends on unknown task_id: {dep!r}"
                )
            dependents[dep].append(task.task_id)
            in_degree[task.task_id] += 1
        deps_by_task[task.task_id] = unique_deps

    return deps_by_task, dependents, in_degree, steps


def _kahn_lexicographical_sort(
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    max_steps: int,
    steps: int,
) -> tuple[tuple[str, ...], int]:
    """Return lexicographically smallest Kahn topological order and updated step count."""
    ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    ordered: list[str] = []

    while ready_heap:
        steps = _consume_step(steps, max_steps)
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        for child in dependents[current]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(ready_heap, child)

    if len(ordered) != len(in_degree):
        raise ValueError("Dependency cycle detected in task graph")

    return tuple(ordered), steps


def _compute_critical_path_depth(
    ordered_ids: tuple[str, ...],
    deps_by_task: dict[str, tuple[str, ...]],
    max_steps: int,
    steps: int,
) -> int:
    """Compute critical-path node depth iteratively in topological order."""
    depth: dict[str, int] = {}
    for task_id in ordered_ids:
        steps = _consume_step(steps, max_steps)
        deps = deps_by_task[task_id]
        if not deps:
            depth[task_id] = 1
        else:
            depth[task_id] = 1 + max(depth[d] for d in deps)
    return max(depth.values())


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate a task DAG and compile a deterministic, bounded ExecutionPlan."""
    _validate_inputs(tasks, max_steps)
    steps = 0
    deps_by_task, dependents, in_degree, steps = _build_graph(tasks, max_steps, steps)
    ordered_ids, steps = _kahn_lexicographical_sort(
        dependents, in_degree, max_steps, steps
    )
    layer_count = _compute_critical_path_depth(
        ordered_ids, deps_by_task, max_steps, steps
    )
    return ExecutionPlan(ordered_task_ids=ordered_ids, layer_count=layer_count)

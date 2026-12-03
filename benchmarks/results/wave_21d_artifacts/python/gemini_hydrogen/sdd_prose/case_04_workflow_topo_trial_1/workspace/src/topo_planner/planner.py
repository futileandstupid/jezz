"""Deterministic, bounded topological execution planner for task DAGs."""

import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_STEPS = 1
_MAX_STEPS = 1_000_000


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    """Validate planner parameters and ensure the task collection is non-empty."""
    if isinstance(max_steps, bool) or max_steps < _MIN_STEPS or max_steps > _MAX_STEPS:
        raise ValueError(
            f"max_steps must be an integer between {_MIN_STEPS} and {_MAX_STEPS}, got {max_steps!r}"
        )
    if len(tasks) == 0:
        raise ValueError("tasks must not be empty")


def _build_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, list[str]], dict[str, tuple[str, ...]], dict[str, int]]:
    """Validate graph integrity and construct adjacency and in-degree mappings."""
    task_ids: set[str] = set()
    for task in tasks:
        if task.task_id in task_ids:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        task_ids.add(task.task_id)

    dependents: dict[str, list[str]] = {task.task_id: [] for task in tasks}
    dedup_deps: dict[str, tuple[str, ...]] = {}
    in_degree: dict[str, int] = {}

    for task in tasks:
        unique_deps = tuple(dict.fromkeys(task.depends_on))
        for dep_id in unique_deps:
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task {task.task_id!r}")
            if dep_id not in task_ids:
                raise ValueError(
                    f"Task {task.task_id!r} depends on unknown task {dep_id!r}"
                )
            dependents[dep_id].append(task.task_id)
        dedup_deps[task.task_id] = unique_deps
        in_degree[task.task_id] = len(unique_deps)

    return dependents, dedup_deps, in_degree


def _run_kahn_schedule(
    task_count: int,
    dependents: dict[str, list[str]],
    dedup_deps: dict[str, tuple[str, ...]],
    in_degree: dict[str, int],
    max_steps: int,
) -> ExecutionPlan:
    """Compute lexicographically smallest Kahn ordering and iterative critical-path depth."""
    ready_heap: list[str] = [
        task_id for task_id, degree in in_degree.items() if degree == 0
    ]
    heapq.heapify(ready_heap)

    ordered: list[str] = []
    depths: dict[str, int] = {}
    steps = 0

    while ready_heap:
        steps += 1
        if steps > max_steps:
            raise ValueError(f"Execution planning exceeded max_steps={max_steps}")

        current = heapq.heappop(ready_heap)
        ordered.append(current)

        deps = dedup_deps[current]
        depths[current] = 1 if not deps else 1 + max(depths[dep] for dep in deps)

        for dependent in dependents[current]:
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                heapq.heappush(ready_heap, dependent)

    if len(ordered) != task_count:
        raise ValueError("Dependency cycle detected in task graph")

    return ExecutionPlan(
        ordered_task_ids=tuple(ordered),
        layer_count=max(depths.values()),
    )


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic execution plan from a tuple of TaskSpec definitions."""
    _validate_inputs(tasks, max_steps)
    dependents, dedup_deps, in_degree = _build_graph(tasks)
    return _run_kahn_schedule(
        task_count=len(tasks),
        dependents=dependents,
        dedup_deps=dedup_deps,
        in_degree=in_degree,
        max_steps=max_steps,
    )

"""Deterministic DAG validation and topological execution planning."""

from collections import defaultdict
import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    """Validate caller-provided task collection and step budget bounds."""
    if max_steps < MIN_MAX_STEPS or max_steps > MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps}"
        )
    if not tasks:
        raise ValueError("tasks must not be empty")


def _build_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, int], dict[str, list[str]], dict[str, tuple[str, ...]]]:
    """Validate task uniqueness/dependencies and build adjacency structures."""
    task_map: dict[str, TaskSpec] = {}
    for task in tasks:
        if task.task_id in task_map:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        task_map[task.task_id] = task

    in_degree: dict[str, int] = {tid: 0 for tid in task_map}
    dependents: dict[str, list[str]] = defaultdict(list)
    unique_deps: dict[str, tuple[str, ...]] = {}

    for task in tasks:
        deps = tuple(dict.fromkeys(task.depends_on))
        for dep_id in deps:
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task {task.task_id!r}")
            if dep_id not in task_map:
                raise ValueError(
                    f"Task {task.task_id!r} depends on unknown task {dep_id!r}"
                )
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1
        unique_deps[task.task_id] = deps

    return in_degree, dependents, unique_deps


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate task DAG and compile a deterministic Kahn execution plan."""
    _validate_inputs(tasks, max_steps)
    in_degree, dependents, unique_deps = _build_graph(tasks)

    ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)

    ordered: list[str] = []
    depths: dict[str, int] = {}
    steps = 0

    while ready_heap:
        steps += 1
        if steps > max_steps:
            raise ValueError(f"Compilation exceeded max_steps limit ({max_steps})")

        current = heapq.heappop(ready_heap)
        ordered.append(current)

        deps = unique_deps[current]
        depths[current] = 1 if not deps else 1 + max(depths[d] for d in deps)

        for dep_tid in dependents[current]:
            in_degree[dep_tid] -= 1
            if in_degree[dep_tid] == 0:
                heapq.heappush(ready_heap, dep_tid)

    if len(ordered) != len(in_degree):
        raise ValueError("Cycle detected in task dependency graph")

    layer_count = max(depths.values())
    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)

import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_MAX_STEPS: int = 1
_MAX_MAX_STEPS: int = 1_000_000


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    """Validate task sequence non-emptiness and max_steps type and bounds."""
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise ValueError("max_steps must be an integer")
    if max_steps < _MIN_MAX_STEPS or max_steps > _MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {_MIN_MAX_STEPS} and {_MAX_MAX_STEPS}"
        )
    if not tasks:
        raise ValueError("tasks must not be empty")


def _consume_step(steps: int, max_steps: int) -> int:
    """Increment step counter and enforce the max_steps execution budget."""
    next_steps = steps + 1
    if next_steps > max_steps:
        raise ValueError("execution exceeded max_steps")
    return next_steps


def _build_graph(
    tasks: tuple[TaskSpec, ...],
    max_steps: int,
) -> tuple[dict[str, int], dict[str, list[str]], int]:
    """Validate task IDs and dependencies, returning in-degrees, adjacency lists, and steps."""
    task_ids: set[str] = set()
    steps = 0
    for task in tasks:
        steps = _consume_step(steps, max_steps)
        if task.task_id in task_ids:
            raise ValueError(f"duplicate task_id: {task.task_id!r}")
        task_ids.add(task.task_id)

    in_degree: dict[str, int] = {task.task_id: 0 for task in tasks}
    dependents: dict[str, list[str]] = {task.task_id: [] for task in tasks}
    for task in tasks:
        for dep_id in dict.fromkeys(task.depends_on):
            steps = _consume_step(steps, max_steps)
            if dep_id == task.task_id:
                raise ValueError(f"self-loop detected on task_id: {task.task_id!r}")
            if dep_id not in task_ids:
                raise ValueError(
                    f"unknown dependency {dep_id!r} for task {task.task_id!r}"
                )
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    return in_degree, dependents, steps


def _run_kahn_with_depth(
    in_degree: dict[str, int],
    dependents: dict[str, list[str]],
    steps: int,
    max_steps: int,
) -> tuple[tuple[str, ...], int]:
    """Compute lexicographical Kahn order and iterative critical-path depth."""
    ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    depth: dict[str, int] = {tid: 1 for tid in ready_heap}
    ordered: list[str] = []
    max_depth = 1

    while ready_heap:
        steps = _consume_step(steps, max_steps)
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        current_depth = depth[current]
        if current_depth > max_depth:
            max_depth = current_depth
        for dependent_id in dependents[current]:
            steps = _consume_step(steps, max_steps)
            candidate_depth = current_depth + 1
            if candidate_depth > depth.get(dependent_id, 1):
                depth[dependent_id] = candidate_depth
            in_degree[dependent_id] -= 1
            if in_degree[dependent_id] == 0:
                heapq.heappush(ready_heap, dependent_id)

    if len(ordered) != len(in_degree):
        remaining = sorted(tid for tid, deg in in_degree.items() if deg > 0)
        raise ValueError(
            f"dependency cycle detected involving tasks: {', '.join(remaining)}"
        )

    return tuple(ordered), max_depth


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile tasks into a deterministic lexicographical ExecutionPlan."""
    _validate_inputs(tasks, max_steps)
    in_degree, dependents, steps = _build_graph(tasks, max_steps)
    ordered_task_ids, layer_count = _run_kahn_with_depth(
        in_degree, dependents, steps, max_steps
    )
    return ExecutionPlan(ordered_task_ids=ordered_task_ids, layer_count=layer_count)

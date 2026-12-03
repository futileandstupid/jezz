import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_STEPS = 1
_MAX_STEPS = 1_000_000


def _consume_step(steps: int, max_steps: int, phase: str) -> int:
    """Increment loop-iteration counter and fail fast if max_steps is exceeded."""
    next_steps = steps + 1
    if next_steps > max_steps:
        raise ValueError(f"Execution exceeded max_steps ({max_steps}) during {phase}")
    return next_steps


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    """Validate top-level planner inputs and step bounds."""
    if len(tasks) == 0:
        raise ValueError("tasks must not be empty")
    if max_steps < _MIN_STEPS or max_steps > _MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {_MIN_STEPS} and {_MAX_STEPS}, got {max_steps}"
        )


def _index_tasks(
    tasks: tuple[TaskSpec, ...],
    max_steps: int,
    steps: int,
) -> tuple[dict[str, tuple[str, ...]], int]:
    """Index tasks by ID, rejecting duplicates and deduplicating per-task dependencies."""
    deps_by_task: dict[str, tuple[str, ...]] = {}
    for task in tasks:
        steps = _consume_step(steps, max_steps, "task indexing")
        if task.task_id in deps_by_task:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        deps_by_task[task.task_id] = tuple(dict.fromkeys(task.depends_on))
    return deps_by_task, steps


def _build_graph(
    deps_by_task: dict[str, tuple[str, ...]],
    max_steps: int,
    steps: int,
) -> tuple[dict[str, list[str]], dict[str, int], int]:
    """Build adjacency lists and in-degrees while validating self-loops and unknown refs."""
    dependents: dict[str, list[str]] = {tid: [] for tid in deps_by_task}
    in_degree: dict[str, int] = {tid: 0 for tid in deps_by_task}

    for task_id, unique_deps in deps_by_task.items():
        for dep_id in unique_deps:
            steps = _consume_step(steps, max_steps, "graph construction")
            if dep_id == task_id:
                raise ValueError(f"Self-loop detected on task {task_id!r}")
            if dep_id not in deps_by_task:
                raise ValueError(
                    f"Task {task_id!r} depends on unknown task {dep_id!r}"
                )
            dependents[dep_id].append(task_id)
            in_degree[task_id] += 1

    return dependents, in_degree, steps


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate a task DAG and compile a deterministic Kahn execution plan."""
    _validate_inputs(tasks, max_steps)

    steps = 0
    deps_by_task, steps = _index_tasks(tasks, max_steps, steps)
    dependents, in_degree, steps = _build_graph(deps_by_task, max_steps, steps)

    ready_heap = [tid for tid, degree in in_degree.items() if degree == 0]
    heapq.heapify(ready_heap)

    ordered: list[str] = []
    depth: dict[str, int] = {}
    layer_count = 1

    while ready_heap:
        steps = _consume_step(steps, max_steps, "topological traversal")
        current = heapq.heappop(ready_heap)
        ordered.append(current)

        deps = deps_by_task[current]
        task_depth = 1 if not deps else 1 + max(depth[dep_id] for dep_id in deps)
        depth[current] = task_depth
        if task_depth > layer_count:
            layer_count = task_depth

        for dependent in dependents[current]:
            steps = _consume_step(steps, max_steps, "edge relaxation")
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                heapq.heappush(ready_heap, dependent)

    if len(ordered) != len(deps_by_task):
        blocked = sorted(tid for tid, degree in in_degree.items() if degree > 0)
        raise ValueError(
            f"Dependency cycle detected involving tasks: {', '.join(blocked)}"
        )

    return ExecutionPlan(
        ordered_task_ids=tuple(ordered),
        layer_count=layer_count,
    )

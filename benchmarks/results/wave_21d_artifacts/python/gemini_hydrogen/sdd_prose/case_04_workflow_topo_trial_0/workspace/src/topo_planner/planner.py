import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_MAX_STEPS = 1
_MAX_MAX_STEPS = 1_000_000


def _increment_step(steps: int, max_steps: int) -> int:
    """Advance the iteration counter and enforce the max_steps budget."""
    next_steps = steps + 1
    if next_steps > max_steps:
        raise ValueError(f"Execution exceeded max_steps budget ({max_steps})")
    return next_steps


def _validate_and_index_tasks(
    tasks: tuple[TaskSpec, ...],
    max_steps: int,
    steps: int,
) -> tuple[set[str], int]:
    """Validate entry bounds and index unique task IDs."""
    if max_steps < _MIN_MAX_STEPS or max_steps > _MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {_MIN_MAX_STEPS} and {_MAX_MAX_STEPS}, got {max_steps}"
        )
    if not tasks:
        raise ValueError("tasks must not be empty")

    task_ids: set[str] = set()
    for task in tasks:
        steps = _increment_step(steps, max_steps)
        if task.task_id in task_ids:
            raise ValueError(f"Duplicate task_id: '{task.task_id}'")
        task_ids.add(task.task_id)

    return task_ids, steps


def _build_dependency_graph(
    tasks: tuple[TaskSpec, ...],
    task_ids: set[str],
    max_steps: int,
    steps: int,
) -> tuple[dict[str, set[str]], dict[str, list[str]], dict[str, int], int]:
    """Validate dependencies, deduplicate edges per task, and build adjacency structures."""
    unique_deps: dict[str, set[str]] = {}
    dependents: dict[str, list[str]] = {task.task_id: [] for task in tasks}
    in_degree: dict[str, int] = {}

    for task in tasks:
        seen_deps: set[str] = set()
        for dep in task.depends_on:
            steps = _increment_step(steps, max_steps)
            if dep == task.task_id:
                raise ValueError(f"Self-loop detected on task '{task.task_id}'")
            if dep not in task_ids:
                raise ValueError(
                    f"Task '{task.task_id}' depends on unknown task '{dep}'"
                )
            if dep not in seen_deps:
                seen_deps.add(dep)
                dependents[dep].append(task.task_id)
        unique_deps[task.task_id] = seen_deps
        in_degree[task.task_id] = len(seen_deps)

    return unique_deps, dependents, in_degree, steps


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate a task DAG and compile a deterministic execution plan."""
    steps = 0
    task_ids, steps = _validate_and_index_tasks(tasks, max_steps, steps)
    unique_deps, dependents, in_degree, steps = _build_dependency_graph(
        tasks, task_ids, max_steps, steps
    )

    ready_heap: list[str] = [
        task_id for task_id, degree in in_degree.items() if degree == 0
    ]
    heapq.heapify(ready_heap)

    ordered: list[str] = []
    depths: dict[str, int] = {}

    while ready_heap:
        steps = _increment_step(steps, max_steps)
        current = heapq.heappop(ready_heap)
        ordered.append(current)

        deps = unique_deps[current]
        depths[current] = 1 if not deps else 1 + max(depths[d] for d in deps)

        for dependent in dependents[current]:
            steps = _increment_step(steps, max_steps)
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                heapq.heappush(ready_heap, dependent)

    if len(ordered) != len(tasks):
        raise ValueError("Dependency graph contains a cycle")

    layer_count = max(depths.values())
    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)

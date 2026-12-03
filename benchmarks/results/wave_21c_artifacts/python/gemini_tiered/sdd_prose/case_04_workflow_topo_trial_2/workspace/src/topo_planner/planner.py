import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000


def _consume_step(steps: int, max_steps: int) -> int:
    """Increment the bounded loop counter and abort immediately if max_steps is exceeded."""
    next_steps = steps + 1
    if next_steps > max_steps:
        raise ValueError(
            f"Graph compilation exceeded max_steps limit of {max_steps}"
        )
    return next_steps


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile tasks into a deterministic lexicographically smallest execution plan."""
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise ValueError(
            "max_steps must be an integer between 1 and 1_000_000 inclusive"
        )
    if max_steps < MIN_MAX_STEPS or max_steps > MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {MIN_MAX_STEPS} and {MAX_MAX_STEPS} inclusive, got {max_steps}"
        )
    if len(tasks) == 0:
        raise ValueError("tasks must contain at least one TaskSpec")

    steps = 0
    known_tasks: dict[str, TaskSpec] = {}
    dependents: dict[str, list[str]] = {}
    in_degree: dict[str, int] = {}
    depths: dict[str, int] = {}

    for task in tasks:
        steps = _consume_step(steps, max_steps)
        if task.task_id in known_tasks:
            raise ValueError(f"Duplicate task_id detected: {task.task_id!r}")
        known_tasks[task.task_id] = task
        dependents[task.task_id] = []
        in_degree[task.task_id] = 0
        depths[task.task_id] = 1

    for task in tasks:
        steps = _consume_step(steps, max_steps)
        seen_deps: set[str] = set()
        for dep_id in task.depends_on:
            steps = _consume_step(steps, max_steps)
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task {task.task_id!r}")
            if dep_id not in known_tasks:
                raise ValueError(
                    f"Task {task.task_id!r} depends on unknown task_id {dep_id!r}"
                )
            if dep_id in seen_deps:
                continue
            seen_deps.add(dep_id)
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    ready_heap: list[str] = []
    for task_id, degree in in_degree.items():
        steps = _consume_step(steps, max_steps)
        if degree == 0:
            ready_heap.append(task_id)

    heapq.heapify(ready_heap)

    ordered: list[str] = []
    max_depth = 1

    while ready_heap:
        steps = _consume_step(steps, max_steps)
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        current_depth = depths[current]
        if current_depth > max_depth:
            max_depth = current_depth

        for dependent in dependents[current]:
            steps = _consume_step(steps, max_steps)
            candidate_depth = current_depth + 1
            if candidate_depth > depths[dependent]:
                depths[dependent] = candidate_depth
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                heapq.heappush(ready_heap, dependent)

    if len(ordered) != len(tasks):
        blocked = sorted(tid for tid, deg in in_degree.items() if deg > 0)
        raise ValueError(
            f"Cycle detected in task dependency graph involving tasks: {', '.join(blocked)}"
        )

    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)

import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000


class _StepBudget:
    """Tracks loop iterations and aborts immediately when max_steps is exceeded."""

    __slots__ = ("_limit", "_count")

    def __init__(self, limit: int) -> None:
        self._limit: int = limit
        self._count: int = 0

    def tick(self) -> None:
        self._count += 1
        if self._count > self._limit:
            raise ValueError(
                f"Execution step budget exceeded: more than {self._limit} iterations required."
            )


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate a task DAG and compute its lexicographically smallest execution plan."""
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise ValueError(
            f"max_steps must be an int between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {type(max_steps).__name__}."
        )
    if max_steps < MIN_MAX_STEPS or max_steps > MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps}."
        )
    if len(tasks) == 0:
        raise ValueError("tasks must contain at least one TaskSpec.")

    budget = _StepBudget(max_steps)

    task_by_id: dict[str, TaskSpec] = {}
    dependents: dict[str, list[str]] = {}
    in_degree: dict[str, int] = {}
    depth: dict[str, int] = {}

    for task in tasks:
        budget.tick()
        if task.task_id in task_by_id:
            raise ValueError(f"Duplicate task_id detected: {task.task_id!r}.")
        task_by_id[task.task_id] = task
        dependents[task.task_id] = []
        in_degree[task.task_id] = 0
        depth[task.task_id] = 1

    for task in tasks:
        budget.tick()
        seen_deps: set[str] = set()
        for dep_id in task.depends_on:
            budget.tick()
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task {task.task_id!r}.")
            if dep_id not in task_by_id:
                raise ValueError(
                    f"Task {task.task_id!r} depends on unknown task {dep_id!r}."
                )
            if dep_id in seen_deps:
                continue
            seen_deps.add(dep_id)
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    ready_heap: list[str] = []
    for tid, deg in in_degree.items():
        budget.tick()
        if deg == 0:
            ready_heap.append(tid)
    heapq.heapify(ready_heap)

    ordered: list[str] = []
    max_depth: int = 1

    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        current_depth = depth[current]
        if current_depth > max_depth:
            max_depth = current_depth

        for dependent_id in dependents[current]:
            budget.tick()
            candidate_depth = current_depth + 1
            if candidate_depth > depth[dependent_id]:
                depth[dependent_id] = candidate_depth
            in_degree[dependent_id] -= 1
            if in_degree[dependent_id] == 0:
                heapq.heappush(ready_heap, dependent_id)

    if len(ordered) != len(tasks):
        blocked = sorted(tid for tid, deg in in_degree.items() if deg > 0)
        raise ValueError(
            f"Dependency cycle detected involving tasks: {', '.join(blocked)}."
        )

    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)

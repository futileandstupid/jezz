import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

MAX_ALLOWED_STEPS: int = 1_000_000


class _StepBudget:
    """Tracks cumulative iteration steps and aborts when max_steps is exceeded."""

    def __init__(self, max_steps: int) -> None:
        self._max_steps = max_steps
        self._used = 0

    def tick(self) -> None:
        """Advance the step counter by one and raise ValueError if the budget is exceeded."""
        self._used += 1
        if self._used > self._max_steps:
            raise ValueError(
                f"Execution planning exceeded max_steps budget ({self._max_steps})"
            )


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    """Validate compile_execution_plan arguments before graph traversal."""
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise ValueError("max_steps must be an integer in range 1..1_000_000")
    if max_steps < 1 or max_steps > MAX_ALLOWED_STEPS:
        raise ValueError(
            f"max_steps must be between 1 and {MAX_ALLOWED_STEPS}, got {max_steps}"
        )
    if not tasks:
        raise ValueError("tasks must not be empty")


def _build_graph(
    tasks: tuple[TaskSpec, ...],
    budget: _StepBudget,
) -> tuple[dict[str, list[str]], dict[str, tuple[str, ...]], dict[str, int]]:
    """Validate task uniqueness/dependencies and build canonical DAG structures."""
    task_ids: set[str] = set()
    dependents: dict[str, list[str]] = {}
    unique_deps: dict[str, tuple[str, ...]] = {}
    in_degree: dict[str, int] = {}

    for task in tasks:
        budget.tick()
        if task.task_id in task_ids:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        task_ids.add(task.task_id)
        dependents[task.task_id] = []
        unique_deps[task.task_id] = ()
        in_degree[task.task_id] = 0

    for task in tasks:
        budget.tick()
        seen_deps: list[str] = []
        seen_set: set[str] = set()
        for dep_id in task.depends_on:
            budget.tick()
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task {task.task_id!r}")
            if dep_id not in task_ids:
                raise ValueError(
                    f"Task {task.task_id!r} depends on unknown task {dep_id!r}"
                )
            if dep_id not in seen_set:
                seen_set.add(dep_id)
                seen_deps.append(dep_id)
                dependents[dep_id].append(task.task_id)
        unique_deps[task.task_id] = tuple(seen_deps)
        in_degree[task.task_id] = len(seen_deps)

    return dependents, unique_deps, in_degree


def _kahn_sort(
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    budget: _StepBudget,
) -> tuple[str, ...]:
    """Compute the lexicographically smallest topological ordering using Kahn's algorithm."""
    ready_heap: list[str] = []
    for task_id, deg in in_degree.items():
        budget.tick()
        if deg == 0:
            heapq.heappush(ready_heap, task_id)

    ordered: list[str] = []
    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        for downstream_id in dependents[current]:
            budget.tick()
            in_degree[downstream_id] -= 1
            if in_degree[downstream_id] == 0:
                heapq.heappush(ready_heap, downstream_id)

    if len(ordered) != len(in_degree):
        raise ValueError("Cycle detected in task dependency graph")

    return tuple(ordered)


def _compute_layer_count(
    ordered_task_ids: tuple[str, ...],
    unique_deps: dict[str, tuple[str, ...]],
    budget: _StepBudget,
) -> int:
    """Compute critical-path node depth iteratively in topological order."""
    depths: dict[str, int] = {}
    max_depth = 1
    for task_id in ordered_task_ids:
        budget.tick()
        deps = unique_deps[task_id]
        if not deps:
            depth = 1
        else:
            dep_max = 0
            for dep_id in deps:
                budget.tick()
                dep_max = max(dep_max, depths[dep_id])
            depth = 1 + dep_max
        depths[task_id] = depth
        if depth > max_depth:
            max_depth = depth
    return max_depth


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic topological execution plan for a task DAG."""
    _validate_inputs(tasks, max_steps)
    budget = _StepBudget(max_steps)
    dependents, unique_deps, in_degree = _build_graph(tasks, budget)
    ordered_task_ids = _kahn_sort(dependents, in_degree, budget)
    layer_count = _compute_layer_count(ordered_task_ids, unique_deps, budget)
    return ExecutionPlan(
        ordered_task_ids=ordered_task_ids,
        layer_count=layer_count,
    )

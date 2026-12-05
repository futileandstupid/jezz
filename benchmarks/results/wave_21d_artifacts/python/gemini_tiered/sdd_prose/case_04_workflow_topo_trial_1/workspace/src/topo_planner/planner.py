"""Bounded deterministic Kahn topological planner and critical-path depth engine."""

import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000
DEFAULT_MAX_STEPS: int = 10_000


class _StepBudget:
    """Tracks loop iterations and aborts immediately when max_steps is exceeded."""

    __slots__ = ("_limit", "_steps")

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._steps = 0

    def consume(self) -> None:
        """Consume one step and raise ValueError if the budget is exceeded."""
        self._steps += 1
        if self._steps > self._limit:
            raise ValueError(
                f"Execution exceeded max_steps limit of {self._limit}"
            )


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    """Validate compile_execution_plan arguments before graph construction."""
    if (
        isinstance(max_steps, bool)
        or not isinstance(max_steps, int)
        or not (MIN_MAX_STEPS <= max_steps <= MAX_MAX_STEPS)
    ):
        raise ValueError(
            f"max_steps must be an integer between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}"
        )
    if len(tasks) == 0:
        raise ValueError("tasks must not be empty")


def _build_graph(
    tasks: tuple[TaskSpec, ...],
    budget: _StepBudget,
) -> tuple[dict[str, int], dict[str, list[str]], dict[str, int]]:
    """Index tasks, validate edges, deduplicate prerequisites, and initialize depth."""
    in_degree: dict[str, int] = {}
    dependents: dict[str, list[str]] = {}
    depth: dict[str, int] = {}

    for task in tasks:
        budget.consume()
        if task.task_id in in_degree:
            raise ValueError(f"Duplicate task_id detected: {task.task_id!r}")
        in_degree[task.task_id] = 0
        dependents[task.task_id] = []
        depth[task.task_id] = 1

    for task in tasks:
        seen_deps: set[str] = set()
        for dep_id in task.depends_on:
            budget.consume()
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task {task.task_id!r}")
            if dep_id not in in_degree:
                raise ValueError(
                    f"Task {task.task_id!r} depends on unknown task_id {dep_id!r}"
                )
            if dep_id in seen_deps:
                continue
            seen_deps.add(dep_id)
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    return in_degree, dependents, depth


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = DEFAULT_MAX_STEPS,
) -> ExecutionPlan:
    """Compile a deterministic lexicographically smallest execution plan for a DAG."""
    _validate_inputs(tasks, max_steps)
    budget = _StepBudget(max_steps)
    in_degree, dependents, depth = _build_graph(tasks, budget)

    ready_heap: list[str] = []
    for task_id, degree in in_degree.items():
        budget.consume()
        if degree == 0:
            heapq.heappush(ready_heap, task_id)

    ordered: list[str] = []
    layer_count: int = 1

    while ready_heap:
        budget.consume()
        current = heapq.heappop(ready_heap)
        ordered.append(current)

        current_depth = depth[current]
        if current_depth > layer_count:
            layer_count = current_depth

        next_depth = current_depth + 1
        for dependent_id in dependents[current]:
            budget.consume()
            if next_depth > depth[dependent_id]:
                depth[dependent_id] = next_depth
            in_degree[dependent_id] -= 1
            if in_degree[dependent_id] == 0:
                heapq.heappush(ready_heap, dependent_id)

    if len(ordered) != len(in_degree):
        blocked = sorted(tid for tid, deg in in_degree.items() if deg > 0)
        raise ValueError(
            f"Dependency cycle detected involving tasks: {', '.join(blocked)}"
        )

    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)

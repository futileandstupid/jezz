from dataclasses import dataclass
import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_MAX_STEPS: int = 1
_MAX_MAX_STEPS: int = 1_000_000


def _validate_max_steps(max_steps: int) -> int:
    """Validate that max_steps is a non-boolean integer within [1, 1_000_000]."""
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise ValueError(f"max_steps must be an int, got {type(max_steps).__name__}")
    if max_steps < _MIN_MAX_STEPS or max_steps > _MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {_MIN_MAX_STEPS} and {_MAX_MAX_STEPS}, got {max_steps}"
        )
    return max_steps


@dataclass(slots=True)
class _StepCounter:
    """Monotonic step budget tracker that aborts immediately when limit is exceeded."""

    limit: int
    count: int = 0

    def tick(self) -> None:
        """Advance step count by one and raise ValueError if the budget is exceeded."""
        self.count += 1
        if self.count > self.limit:
            raise ValueError(f"Execution exceeded max_steps limit of {self.limit}")


def _build_dependency_graph(
    tasks: tuple[TaskSpec, ...],
    budget: _StepCounter,
) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Validate task uniqueness and edges, deduplicating per-task dependencies."""
    dependents: dict[str, list[str]] = {}
    in_degree: dict[str, int] = {}

    for task in tasks:
        budget.tick()
        if task.task_id in in_degree:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        in_degree[task.task_id] = 0
        dependents[task.task_id] = []

    for task in tasks:
        budget.tick()
        seen_deps: set[str] = set()
        for dep_id in task.depends_on:
            budget.tick()
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task_id: {task.task_id!r}")
            if dep_id not in in_degree:
                raise ValueError(
                    f"Task {task.task_id!r} references unknown dependency: {dep_id!r}"
                )
            if dep_id in seen_deps:
                continue
            seen_deps.add(dep_id)
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    return dependents, in_degree


def _run_lexicographical_kahn(
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    total_tasks: int,
    budget: _StepCounter,
) -> tuple[tuple[str, ...], int]:
    """Run iterative min-heap Kahn traversal and compute critical-path depth."""
    depth: dict[str, int] = {}
    ready: list[str] = []

    for task_id, deg in in_degree.items():
        budget.tick()
        depth[task_id] = 1
        if deg == 0:
            ready.append(task_id)

    heapq.heapify(ready)
    ordered: list[str] = []
    max_depth: int = 1

    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        ordered.append(current)
        current_depth = depth[current]
        if current_depth > max_depth:
            max_depth = current_depth

        for dependent in dependents[current]:
            budget.tick()
            candidate_depth = current_depth + 1
            if candidate_depth > depth[dependent]:
                depth[dependent] = candidate_depth
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                heapq.heappush(ready, dependent)

    if len(ordered) != total_tasks:
        remaining = sorted(tid for tid, deg in in_degree.items() if deg > 0)
        raise ValueError(f"Dependency cycle detected involving tasks: {remaining}")

    return tuple(ordered), max_depth


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic lexicographical topological ExecutionPlan for a task DAG."""
    validated_limit = _validate_max_steps(max_steps)
    if len(tasks) == 0:
        raise ValueError("tasks must not be empty")

    budget = _StepCounter(limit=validated_limit)
    dependents, in_degree = _build_dependency_graph(tasks, budget)
    ordered_task_ids, layer_count = _run_lexicographical_kahn(
        dependents=dependents,
        in_degree=in_degree,
        total_tasks=len(tasks),
        budget=budget,
    )
    return ExecutionPlan(ordered_task_ids=ordered_task_ids, layer_count=layer_count)

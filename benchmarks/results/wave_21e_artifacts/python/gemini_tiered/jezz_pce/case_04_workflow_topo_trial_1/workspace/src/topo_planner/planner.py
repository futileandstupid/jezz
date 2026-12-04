"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq

import icontract

from jezz.guards import LoopBudget, jezz_callable
from topo_planner.contracts import ExecutionPlan, MaxSteps, TaskBatch, TaskId


def _build_graph(
    tasks: TaskBatch,
) -> tuple[dict[TaskId, tuple[TaskId, ...]], dict[TaskId, list[TaskId]], dict[TaskId, int]]:
    """Validate task uniqueness and dependency references, returning graph structures."""
    deps_by_id: dict[TaskId, tuple[TaskId, ...]] = {}
    for task in tasks:
        if task.task_id in deps_by_id:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        deps_by_id[task.task_id] = tuple(dict.fromkeys(task.depends_on))

    dependents: dict[TaskId, list[TaskId]] = {tid: [] for tid in deps_by_id}
    in_degree: dict[TaskId, int] = {tid: len(deps) for tid, deps in deps_by_id.items()}
    for tid, deps in deps_by_id.items():
        for dep in deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected on task_id: {tid!r}")
            if dep not in deps_by_id:
                raise ValueError(f"Task {tid!r} depends on unknown task_id: {dep!r}")
            dependents[dep].append(tid)
    return deps_by_id, dependents, in_degree


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(lambda tasks, result: len(result.ordered_task_ids) == len(tasks))
@icontract.ensure(lambda result: result.layer_count >= 1)
@jezz_callable
def compile_execution_plan(
    tasks: TaskBatch,
    *,
    max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographically smallest Kahn topological execution plan."""
    if not tasks:
        raise ValueError("tasks must not be empty")
    deps_by_id, dependents, in_degree = _build_graph(tasks)
    ready: list[TaskId] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    budget = LoopBudget(max_steps=max_steps)
    ordered: list[TaskId] = []
    depths: dict[TaskId, int] = {}

    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        ordered.append(current)
        cur_deps = deps_by_id[current]
        depths[current] = 1 if not cur_deps else 1 + max(depths[dep] for dep in cur_deps)
        for child in dependents[current]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(ready, child)

    if len(ordered) != len(deps_by_id):
        raise ValueError("Dependency cycle detected in task graph")
    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max(depths.values()))

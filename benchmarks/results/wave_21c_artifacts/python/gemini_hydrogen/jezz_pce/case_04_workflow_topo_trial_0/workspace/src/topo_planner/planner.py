"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from pydantic import Field

from jezz.guards import LoopBudget, PositiveInt, jezz_callable
from topo_planner.contracts import ExecutionPlan, MaxSteps, TaskId, TaskSpec


def _build_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[
    dict[TaskId, tuple[TaskId, ...]],
    dict[TaskId, int],
    dict[TaskId, list[TaskId]],
]:
    """Validate task uniqueness/references and build adjacency structures."""
    deps_map: dict[TaskId, tuple[TaskId, ...]] = {}
    for task in tasks:
        if task.task_id in deps_map:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        deps_map[task.task_id] = tuple(dict.fromkeys(task.depends_on))
    in_degree: dict[TaskId, int] = {tid: len(deps) for tid, deps in deps_map.items()}
    dependents: dict[TaskId, list[TaskId]] = {tid: [] for tid in deps_map}
    for tid, deps in deps_map.items():
        for dep in deps:
            if dep not in deps_map:
                raise ValueError(f"Task {tid!r} depends on unknown task_id: {dep!r}")
            if dep == tid:
                raise ValueError(f"Self-loop detected on task_id: {tid!r}")
            dependents[dep].append(tid)
    return deps_map, in_degree, dependents


def _run_kahn(
    in_degree: dict[TaskId, int],
    dependents: dict[TaskId, list[TaskId]],
    max_steps: MaxSteps,
) -> tuple[TaskId, ...]:
    """Execute step-bounded lexicographic Kahn topological sort."""
    ready: list[TaskId] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    ordered: list[TaskId] = []
    budget = LoopBudget(max_steps=max_steps)
    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        ordered.append(current)
        for child in dependents[current]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(ready, child)
    if len(ordered) != len(in_degree):
        raise ValueError("Dependency cycle detected in task graph")
    return tuple(ordered)


def _compute_layer_count(
    ordered: tuple[TaskId, ...],
    deps_map: dict[TaskId, tuple[TaskId, ...]],
) -> PositiveInt:
    """Compute critical-path node depth over topological order without recursion."""
    depths: dict[TaskId, int] = {}
    for tid in ordered:
        depths[tid] = 1 + max((depths[dep] for dep in deps_map[tid]), default=0)
    return max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(
    lambda tasks, result: len(result.ordered_task_ids) == len(tasks)
    and result.layer_count >= 1
)
@jezz_callable
def compile_execution_plan(
    tasks: Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)],
    *,
    max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn topological execution plan."""
    if not tasks:
        raise ValueError("tasks must not be empty")
    deps_map, in_degree, dependents = _build_graph(tasks)
    ordered = _run_kahn(in_degree, dependents, max_steps)
    layer_count = _compute_layer_count(ordered, deps_map)
    return ExecutionPlan(ordered_task_ids=ordered, layer_count=layer_count)

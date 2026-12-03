"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from jezz.guards import LoopBudget, jezz_callable
from pydantic import Field

from topo_planner.contracts import ExecutionPlan, MaxSteps, TaskSpec


def _build_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, list[str]], dict[str, int], dict[str, tuple[str, ...]]]:
    """Validate task uniqueness and dependency references, returning adjacency and in-degrees."""
    task_map: dict[str, tuple[str, ...]] = {}
    for task in tasks:
        if task.task_id in task_map:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        task_map[task.task_id] = task.depends_on

    dependents: dict[str, list[str]] = {tid: [] for tid in task_map}
    in_degree: dict[str, int] = {tid: 0 for tid in task_map}
    for tid, deps in task_map.items():
        unique_deps = tuple(dict.fromkeys(deps))
        for dep in unique_deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected on task {tid!r}")
            if dep not in task_map:
                raise ValueError(f"Unknown dependency {dep!r} for task {tid!r}")
            dependents[dep].append(tid)
        in_degree[tid] = len(unique_deps)
    return dependents, in_degree, task_map


def _kahn_sort(
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    task_map: dict[str, tuple[str, ...]],
    max_steps: int,
) -> tuple[tuple[str, ...], int]:
    """Run step-bounded lexicographic Kahn sort and compute critical-path layer depth."""
    ready = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    ordered: list[str] = []
    depths: dict[str, int] = {}
    budget = LoopBudget(max_steps=max_steps)

    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        ordered.append(current)
        depths[current] = 1 + max((depths[dep] for dep in task_map[current]), default=0)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready, nxt)

    if len(ordered) != len(task_map):
        raise ValueError("Dependency cycle detected among tasks")
    return tuple(ordered), max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(
    lambda tasks, result: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1
)
@jezz_callable
def compile_execution_plan(
    tasks: Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)],
    *, max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn topological execution plan."""
    dependents, in_degree, task_map = _build_graph(tasks)
    ordered_ids, layer_count = _kahn_sort(dependents, in_degree, task_map, max_steps)
    return ExecutionPlan(ordered_task_ids=ordered_ids, layer_count=layer_count)

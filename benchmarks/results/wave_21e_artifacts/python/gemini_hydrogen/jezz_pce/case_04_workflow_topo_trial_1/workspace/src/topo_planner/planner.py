"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from pydantic import Field

from jezz.guards import LoopBudget, PositiveInt, jezz_callable
from topo_planner.contracts import ExecutionPlan, StepBudget, TaskId, TaskSpec


def _index_tasks(tasks: tuple[TaskSpec, ...]) -> dict[TaskId, tuple[TaskId, ...]]:
    """Index unique tasks by task_id and deduplicate their dependency lists."""
    deps_map: dict[TaskId, tuple[TaskId, ...]] = {}
    for task in tasks:
        if task.task_id in deps_map:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        deps_map[task.task_id] = tuple(dict.fromkeys(task.depends_on))
    return deps_map


def _build_adjacency(
    deps_map: dict[TaskId, tuple[TaskId, ...]],
) -> tuple[dict[TaskId, int], dict[TaskId, list[TaskId]]]:
    """Validate dependencies and build in-degree counts and forward adjacency lists."""
    in_degree: dict[TaskId, int] = {tid: len(deps) for tid, deps in deps_map.items()}
    dependents: dict[TaskId, list[TaskId]] = {tid: [] for tid in deps_map}
    for tid, deps in deps_map.items():
        for dep in deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected on task_id: {tid!r}")
            if dep not in deps_map:
                raise ValueError(f"Unknown dependency {dep!r} for task_id {tid!r}")
            dependents[dep].append(tid)
    return in_degree, dependents


def _run_kahn(
    deps_map: dict[TaskId, tuple[TaskId, ...]],
    in_degree: dict[TaskId, int],
    dependents: dict[TaskId, list[TaskId]],
    max_steps: StepBudget,
) -> tuple[tuple[TaskId, ...], PositiveInt]:
    """Execute step-bounded lexicographic Kahn topological sort and compute depth."""
    ready_heap: list[TaskId] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    budget = LoopBudget(max_steps=max_steps)
    ordered: list[TaskId] = []
    depth: dict[TaskId, PositiveInt] = {}

    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        deps = deps_map[current]
        depth[current] = 1 if not deps else 1 + max(depth[d] for d in deps)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready_heap, nxt)

    if len(ordered) != len(deps_map):
        raise ValueError("Dependency cycle detected in task graph.")
    return tuple(ordered), max(depth.values())


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(lambda tasks, result: len(result.ordered_task_ids) == len(tasks))
@icontract.ensure(lambda tasks, result: 1 <= result.layer_count <= len(tasks))
@jezz_callable
def compile_execution_plan(
    tasks: Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)],
    *,
    max_steps: StepBudget = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographically smallest Kahn execution plan."""
    deps_map = _index_tasks(tasks)
    in_degree, dependents = _build_adjacency(deps_map)
    ordered_ids, layer_count = _run_kahn(deps_map, in_degree, dependents, max_steps)
    return ExecutionPlan(ordered_task_ids=ordered_ids, layer_count=layer_count)

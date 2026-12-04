"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from jezz.guards import LoopBudget, jezz_callable
from pydantic import Field

from topo_planner.contracts import ExecutionPlan, MaxStepsInt, TaskIdStr, TaskSpec

type TasksTuple = Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)]


def _index_tasks(tasks: tuple[TaskSpec, ...]) -> dict[TaskIdStr, tuple[TaskIdStr, ...]]:
    """Index tasks by ID and reject duplicate task_id entries."""
    deps_by_id: dict[TaskIdStr, tuple[TaskIdStr, ...]] = {}
    for task in tasks:
        if task.task_id in deps_by_id:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        deps_by_id[task.task_id] = tuple(dict.fromkeys(task.depends_on))
    return deps_by_id


def _build_adjacency(
    deps_by_id: dict[TaskIdStr, tuple[TaskIdStr, ...]],
) -> tuple[dict[TaskIdStr, list[TaskIdStr]], dict[TaskIdStr, int]]:
    """Validate dependency references and build forward adjacency and in-degree maps."""
    dependents: dict[TaskIdStr, list[TaskIdStr]] = {tid: [] for tid in deps_by_id}
    in_degree: dict[TaskIdStr, int] = {}
    for tid, deps in deps_by_id.items():
        for dep in deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected on task_id: {tid!r}")
            if dep not in deps_by_id:
                raise ValueError(f"Unknown dependency {dep!r} referenced by {tid!r}")
            dependents[dep].append(tid)
        in_degree[tid] = len(deps)
    return dependents, in_degree


def _run_kahn_order(
    deps_by_id: dict[TaskIdStr, tuple[TaskIdStr, ...]],
    dependents: dict[TaskIdStr, list[TaskIdStr]],
    in_degree: dict[TaskIdStr, int],
    max_steps: int,
) -> tuple[tuple[TaskIdStr, ...], int]:
    """Execute step-bounded lexicographic Kahn topological sort and compute max depth."""
    budget = LoopBudget(max_steps=max_steps)
    ready: list[TaskIdStr] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    ordered: list[TaskIdStr] = []
    depths: dict[TaskIdStr, int] = {}
    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        ordered.append(current)
        depths[current] = 1 + max((depths[d] for d in deps_by_id[current]), default=0)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready, nxt)
    if len(ordered) != len(deps_by_id):
        raise ValueError("Dependency cycle detected in task graph")
    return tuple(ordered), max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(
    lambda tasks, result: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1
)
@jezz_callable
def compile_execution_plan(
    tasks: TasksTuple,
    *,
    max_steps: MaxStepsInt = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn topological plan from task specs."""
    deps_by_id = _index_tasks(tasks)
    dependents, in_degree = _build_adjacency(deps_by_id)
    ordered_task_ids, layer_count = _run_kahn_order(
        deps_by_id,
        dependents,
        in_degree,
        max_steps,
    )
    return ExecutionPlan(ordered_task_ids=ordered_task_ids, layer_count=layer_count)

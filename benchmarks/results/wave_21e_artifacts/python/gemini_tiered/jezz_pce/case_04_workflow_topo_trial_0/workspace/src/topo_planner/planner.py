"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from jezz.guards import LoopBudget, jezz_callable
from pydantic import Field
from topo_planner.contracts import ExecutionPlan, StepLimit, TaskSpec


def _build_task_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, tuple[str, ...]], dict[str, list[str]], dict[str, int]]:
    """Validate task IDs and dependency references and build adjacency structures."""
    deps_map: dict[str, tuple[str, ...]] = {}
    dependents: dict[str, list[str]] = {}
    for task in tasks:
        if task.task_id in deps_map:
            raise ValueError(f"Duplicate task_id: {task.task_id}")
        deps_map[task.task_id] = task.depends_on
        dependents[task.task_id] = []

    in_degree: dict[str, int] = {}
    for task in tasks:
        unique_deps = tuple(dict.fromkeys(task.depends_on))
        in_degree[task.task_id] = len(unique_deps)
        for dep in unique_deps:
            if dep == task.task_id:
                raise ValueError(f"Self-loop detected on task_id: {task.task_id}")
            if dep not in deps_map:
                raise ValueError(f"Unknown dependency {dep!r} referenced by {task.task_id!r}")
            dependents[dep].append(task.task_id)

    return deps_map, dependents, in_degree


def _run_kahn_order(
    deps_map: dict[str, tuple[str, ...]],
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    max_steps: StepLimit,
) -> tuple[tuple[str, ...], int]:
    """Compute lexicographically smallest Kahn order and critical-path layer depth."""
    ready: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    order: list[str] = []
    depths: dict[str, int] = {}
    budget = LoopBudget(max_steps=max_steps)

    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        order.append(current)
        depths[current] = 1 + max((depths[dep] for dep in deps_map[current]), default=0)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready, nxt)

    if len(order) != len(deps_map):
        raise ValueError("Dependency cycle detected in task graph")

    return tuple(order), max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1, "tasks must be non-empty")
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000, "max_steps must be in 1..1_000_000")
@icontract.ensure(
    lambda result, tasks: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1,
    "ExecutionPlan must cover all tasks with positive layer_count",
)
@jezz_callable
def compile_execution_plan(
    tasks: Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)],
    *,
    max_steps: StepLimit = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographically smallest Kahn topological execution plan."""
    deps_map, dependents, in_degree = _build_task_graph(tasks)
    ordered_task_ids, layer_count = _run_kahn_order(deps_map, dependents, in_degree, max_steps)
    return ExecutionPlan(ordered_task_ids=ordered_task_ids, layer_count=layer_count)

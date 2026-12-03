"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from jezz.guards import LoopBudget, jezz_callable
from pydantic import Field

from topo_planner.contracts import ExecutionPlan, MaxSteps, TaskSpec


def _build_dependency_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, tuple[str, ...]], dict[str, list[str]], dict[str, int]]:
    """Validate task uniqueness/references and build adjacency and in-degree maps."""
    deps_by_id: dict[str, tuple[str, ...]] = {}
    for spec in tasks:
        if spec.task_id in deps_by_id:
            raise ValueError(f"Duplicate task_id: {spec.task_id!r}")
        deps_by_id[spec.task_id] = tuple(dict.fromkeys(spec.depends_on))

    dependents: dict[str, list[str]] = {tid: [] for tid in deps_by_id}
    in_degree: dict[str, int] = {}
    for tid, deps in deps_by_id.items():
        in_degree[tid] = len(deps)
        for dep in deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected on task_id: {tid!r}")
            if dep not in deps_by_id:
                raise ValueError(f"Unknown dependency {dep!r} for task_id {tid!r}")
            dependents[dep].append(tid)

    return deps_by_id, dependents, in_degree


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(
    lambda tasks, result: len(result.ordered_task_ids) == len(tasks)
    and 1 <= result.layer_count <= len(tasks)
)
@jezz_callable
def compile_execution_plan(
    tasks: Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)],
    *, 
    max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn topological plan and critical-path depth."""
    deps_by_id, dependents, in_degree = _build_dependency_graph(tasks)
    ready = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)

    budget = LoopBudget(max_steps=max_steps)
    ordered: list[str] = []
    depths: dict[str, int] = {}

    while ready:
        budget.tick()
        tid = heapq.heappop(ready)
        ordered.append(tid)
        depths[tid] = 1 + max((depths[d] for d in deps_by_id[tid]), default=0)
        for child in dependents[tid]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(ready, child)

    if len(ordered) != len(tasks):
        raise ValueError("Dependency cycle detected in task graph.")

    return ExecutionPlan(
        ordered_task_ids=tuple(ordered),
        layer_count=max(depths.values()),
    )

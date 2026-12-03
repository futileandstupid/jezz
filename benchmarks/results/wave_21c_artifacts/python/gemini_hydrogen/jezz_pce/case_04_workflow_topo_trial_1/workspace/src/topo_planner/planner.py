"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq

import icontract

from jezz.guards import LoopBudget, jezz_callable
from topo_planner.contracts import (
    ExecutionPlan,
    MaxStepsInt,
    TaskSpecTuple,
)


def _build_graph(
    tasks: TaskSpecTuple,
) -> tuple[dict[str, tuple[str, ...]], dict[str, list[str]], dict[str, int]]:
    """Validate task IDs and dependency edges and build adjacency structures."""
    deps_by_id: dict[str, tuple[str, ...]] = {}
    for spec in tasks:
        if spec.task_id in deps_by_id:
            raise ValueError(f"Duplicate task_id: {spec.task_id!r}")
        deps_by_id[spec.task_id] = tuple(dict.fromkeys(spec.depends_on))

    dependents: dict[str, list[str]] = {tid: [] for tid in deps_by_id}
    in_degree: dict[str, int] = {}
    for tid, deps in deps_by_id.items():
        for dep in deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected for task_id: {tid!r}")
            if dep not in deps_by_id:
                raise ValueError(f"Unknown dependency {dep!r} for task_id {tid!r}")
            dependents[dep].append(tid)
        in_degree[tid] = len(deps)
    return deps_by_id, dependents, in_degree


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(lambda result, tasks: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1)
@jezz_callable
def compile_execution_plan(
    tasks: TaskSpecTuple,
    *,
    max_steps: MaxStepsInt = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographically smallest Kahn topological execution plan."""
    if not tasks:
        raise ValueError("tasks must not be empty")
    deps_by_id, dependents, in_degree = _build_graph(tasks)
    ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    budget = LoopBudget(max_steps=max_steps)
    ordered: list[str] = []
    depths: dict[str, int] = {}
    while ready_heap:
        budget.tick()
        tid = heapq.heappop(ready_heap)
        ordered.append(tid)
        deps = deps_by_id[tid]
        depths[tid] = 1 if not deps else 1 + max(depths[d] for d in deps)
        for nxt in dependents[tid]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready_heap, nxt)
    if len(ordered) != len(deps_by_id):
        raise ValueError("Dependency cycle detected in task graph")
    return ExecutionPlan(
        ordered_task_ids=tuple(ordered),
        layer_count=max(depths.values()),
    )

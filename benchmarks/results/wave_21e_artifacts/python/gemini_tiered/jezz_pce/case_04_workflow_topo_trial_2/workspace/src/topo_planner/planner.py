"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq

import icontract
from jezz.guards import LoopBudget, jezz_callable

from topo_planner.contracts import (
    ExecutionPlan,
    MaxSteps,
    OrderedTaskIds,
    TaskSpecTuple,
)


def _index_tasks(tasks: TaskSpecTuple) -> dict[str, tuple[str, ...]]:
    """Index tasks by ID, rejecting duplicates and self-loops."""
    deps_by_id: dict[str, tuple[str, ...]] = {}
    for spec in tasks:
        if spec.task_id in deps_by_id:
            raise ValueError(f"Duplicate task_id: {spec.task_id!r}")
        if spec.task_id in spec.depends_on:
            raise ValueError(f"Task {spec.task_id!r} cannot depend on itself")
        deps_by_id[spec.task_id] = tuple(dict.fromkeys(spec.depends_on))
    return deps_by_id


def _build_adjacency(
    deps_by_id: dict[str, tuple[str, ...]],
) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Build downstream adjacency lists and in-degree counts, rejecting unknown deps."""
    dependents: dict[str, list[str]] = {tid: [] for tid in deps_by_id}
    in_degree: dict[str, int] = {}
    for tid, deps in deps_by_id.items():
        in_degree[tid] = len(deps)
        for dep_id in deps:
            if dep_id not in deps_by_id:
                raise ValueError(
                    f"Task {tid!r} depends on unknown task_id {dep_id!r}"
                )
            dependents[dep_id].append(tid)
    return dependents, in_degree


def _run_kahn(
    deps_by_id: dict[str, tuple[str, ...]],
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    max_steps: MaxSteps,
) -> tuple[OrderedTaskIds, int]:
    """Execute lexicographic Kahn sort with step budget and critical-path depth."""
    budget = LoopBudget(max_steps=max_steps)
    heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(heap)
    ordered: list[str] = []
    depths: dict[str, int] = {}
    max_depth = 0

    while heap:
        budget.tick()
        tid = heapq.heappop(heap)
        ordered.append(tid)
        deps = deps_by_id[tid]
        depth = 1 if not deps else 1 + max(depths[d] for d in deps)
        depths[tid] = depth
        max_depth = max(max_depth, depth)
        for child in dependents[tid]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(heap, child)

    if len(ordered) != len(deps_by_id):
        raise ValueError("Dependency cycle detected in task graph")
    return tuple(ordered), max_depth


@icontract.require(lambda tasks: len(tasks) >= 1, "tasks must be non-empty")
@icontract.require(
    lambda max_steps: 1 <= max_steps <= 1_000_000,
    "max_steps must be in 1..1_000_000",
)
@icontract.ensure(
    lambda result, tasks: len(result.ordered_task_ids) == len(tasks)
    and result.layer_count >= 1,
    "plan must schedule every task with positive layer_count",
)
@jezz_callable
def compile_execution_plan(
    tasks: TaskSpecTuple,
    *,
    max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn execution plan for a task DAG."""
    deps_by_id = _index_tasks(tasks)
    dependents, in_degree = _build_adjacency(deps_by_id)
    ordered_task_ids, layer_count = _run_kahn(
        deps_by_id,
        dependents,
        in_degree,
        max_steps,
    )
    return ExecutionPlan(
        ordered_task_ids=ordered_task_ids,
        layer_count=layer_count,
    )


__all__ = ["compile_execution_plan"]

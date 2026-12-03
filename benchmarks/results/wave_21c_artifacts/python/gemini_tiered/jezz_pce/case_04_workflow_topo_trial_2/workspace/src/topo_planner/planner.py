"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq

import icontract
from jezz.guards import LoopBudget, jezz_callable

from topo_planner.contracts import (
    ExecutionPlan,
    MaxSteps,
    TaskId,
    TaskSpecTuple,
)


def _build_dependency_graph(
    tasks: TaskSpecTuple,
) -> tuple[dict[TaskId, set[TaskId]], dict[TaskId, list[TaskId]], dict[TaskId, int]]:
    """Validate task IDs and dependency edges, returning deps, dependents, and in-degrees."""
    deps_by_id: dict[TaskId, set[TaskId]] = {}
    for task in tasks:
        if task.task_id in deps_by_id:
            raise ValueError(f"Duplicate task_id detected: {task.task_id!r}")
        deps_by_id[task.task_id] = set(task.depends_on)

    dependents: dict[TaskId, list[TaskId]] = {tid: [] for tid in deps_by_id}
    in_degree: dict[TaskId, int] = dict.fromkeys(deps_by_id, 0)
    for task_id, deps in deps_by_id.items():
        for dep in deps:
            if dep == task_id:
                raise ValueError(f"Self-loop detected on task {task_id!r}")
            if dep not in deps_by_id:
                raise ValueError(f"Task {task_id!r} references unknown dependency {dep!r}")
            dependents[dep].append(task_id)
            in_degree[task_id] += 1
    return deps_by_id, dependents, in_degree


def _run_kahn_pass(
    deps_by_id: dict[TaskId, set[TaskId]],
    dependents: dict[TaskId, list[TaskId]],
    in_degree: dict[TaskId, int],
    max_steps: MaxSteps,
) -> tuple[list[TaskId], dict[TaskId, int]]:
    """Execute lexicographic Kahn traversal under a strict LoopBudget."""
    ready_heap: list[TaskId] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    budget = LoopBudget(max_steps=max_steps)
    ordered: list[TaskId] = []
    depths: dict[TaskId, int] = {}

    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        node_deps = deps_by_id[current]
        depths[current] = 1 if not node_deps else 1 + max(depths[dep] for dep in node_deps)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready_heap, nxt)

    if len(ordered) != len(deps_by_id):
        raise ValueError("Dependency cycle detected in task graph")
    return ordered, depths


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(lambda tasks, result: len(result.ordered_task_ids) == len(tasks))
@icontract.ensure(lambda tasks, result: 1 <= result.layer_count <= len(tasks))
@jezz_callable
def compile_execution_plan(
    tasks: TaskSpecTuple,
    *,
    max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic lexicographic Kahn ExecutionPlan with critical-path depth."""
    deps_by_id, dependents, in_degree = _build_dependency_graph(tasks)
    ordered, depths = _run_kahn_pass(deps_by_id, dependents, in_degree, max_steps)
    return ExecutionPlan(
        ordered_task_ids=tuple(ordered),
        layer_count=max(depths.values()),
    )


__all__ = ["compile_execution_plan"]

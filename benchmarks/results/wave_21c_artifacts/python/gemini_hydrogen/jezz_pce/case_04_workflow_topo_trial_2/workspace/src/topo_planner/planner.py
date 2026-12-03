import heapq
from typing import Annotated

import icontract
from pydantic import Field

from jezz.guards import LoopBudget, jezz_callable
from topo_planner.contracts import ExecutionPlan, MaxSteps, TaskId, TaskSpec


def _build_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[TaskId, set[TaskId]], dict[TaskId, int], dict[TaskId, list[TaskId]]]:
    """Validate task IDs and dependencies, returning dependency sets, indegrees, and adjacency."""
    task_deps: dict[TaskId, set[TaskId]] = {}
    for task in tasks:
        if task.task_id in task_deps:
            raise ValueError(f"Duplicate task_id: {task.task_id}")
        task_deps[task.task_id] = set(task.depends_on)
    indeg: dict[TaskId, int] = {tid: 0 for tid in task_deps}
    adj: dict[TaskId, list[TaskId]] = {tid: [] for tid in task_deps}
    for tid, deps in task_deps.items():
        for dep in deps:
            if dep not in task_deps:
                raise ValueError(f"Task {tid!r} depends on unknown task {dep!r}")
            if dep == tid:
                raise ValueError(f"Self-loop detected on task {tid!r}")
            adj[dep].append(tid)
            indeg[tid] += 1
    return task_deps, indeg, adj


def _kahn_lexicographic(
    task_deps: dict[TaskId, set[TaskId]],
    indeg: dict[TaskId, int],
    adj: dict[TaskId, list[TaskId]],
    max_steps: MaxSteps,
) -> tuple[tuple[TaskId, ...], int]:
    """Run step-bounded lexicographic Kahn sort and compute critical-path depth."""
    heap: list[TaskId] = [tid for tid, deg in indeg.items() if deg == 0]
    heapq.heapify(heap)
    budget = LoopBudget(max_steps=max_steps)
    ordered: list[TaskId] = []
    depths: dict[TaskId, int] = {}
    while heap:
        budget.tick()
        cur = heapq.heappop(heap)
        ordered.append(cur)
        deps = task_deps[cur]
        depths[cur] = 1 if not deps else 1 + max(depths[d] for d in deps)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                heapq.heappush(heap, nxt)
    if len(ordered) != len(task_deps):
        raise ValueError("Dependency cycle detected in task graph")
    return tuple(ordered), max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(lambda result, tasks: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1)
@jezz_callable
def compile_execution_plan(
    tasks: Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)],
    *,
    max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn execution plan with cycle detection."""
    task_deps, indeg, adj = _build_graph(tasks)
    ordered_ids, layer_count = _kahn_lexicographic(task_deps, indeg, adj, max_steps)
    return ExecutionPlan(ordered_task_ids=ordered_ids, layer_count=layer_count)

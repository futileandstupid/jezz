"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq

import icontract

from jezz.guards import LoopBudget, jezz_callable
from topo_planner.contracts import ExecutionPlan, StepBudget, TaskId, TaskSpec


def _build_dependency_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[TaskId, frozenset[TaskId]], dict[TaskId, list[TaskId]], dict[TaskId, int]]:
    """Validate task uniqueness/references and build adjacency and in-degree maps."""
    deps_by_id: dict[TaskId, frozenset[TaskId]] = {}
    for spec in tasks:
        if spec.task_id in deps_by_id:
            raise ValueError(f"Duplicate task_id: {spec.task_id!r}")
        deps_by_id[spec.task_id] = frozenset(spec.depends_on)

    dependents: dict[TaskId, list[TaskId]] = {tid: [] for tid in deps_by_id}
    in_degree: dict[TaskId, int] = dict.fromkeys(deps_by_id, 0)
    for tid, deps in deps_by_id.items():
        for dep in deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected for task_id: {tid!r}")
            if dep not in deps_by_id:
                raise ValueError(f"Unknown dependency {dep!r} for task {tid!r}")
            dependents[dep].append(tid)
            in_degree[tid] += 1
    return deps_by_id, dependents, in_degree


def _run_kahn_order(
    deps_by_id: dict[TaskId, frozenset[TaskId]],
    dependents: dict[TaskId, list[TaskId]],
    in_degree: dict[TaskId, int],
    max_steps: StepBudget,
) -> tuple[tuple[TaskId, ...], int]:
    """Compute the lexicographically smallest Kahn order and critical-path depth."""
    budget = LoopBudget(max_steps=max_steps)
    ready_heap: list[TaskId] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    ordered: list[TaskId] = []
    depths: dict[TaskId, int] = {}

    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        depths[current] = 1 + max((depths[dep] for dep in deps_by_id[current]), default=0)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready_heap, nxt)

    if len(ordered) != len(deps_by_id):
        raise ValueError("Dependency cycle detected in task graph.")
    return tuple(ordered), max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(lambda tasks, result: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1)
@jezz_callable
def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *, max_steps: StepBudget = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographically smallest Kahn execution plan."""
    deps_by_id, dependents, in_degree = _build_dependency_graph(tasks)
    ordered_ids, layer_count = _run_kahn_order(deps_by_id, dependents, in_degree, max_steps)
    return ExecutionPlan(ordered_task_ids=ordered_ids, layer_count=layer_count)

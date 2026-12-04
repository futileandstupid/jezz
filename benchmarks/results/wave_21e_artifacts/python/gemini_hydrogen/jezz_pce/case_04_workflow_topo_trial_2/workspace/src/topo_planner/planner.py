"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from pydantic import Field

from jezz.guards import LoopBudget, PositiveInt, jezz_callable
from topo_planner.contracts import ExecutionPlan, StepBudget, TaskSpec

type TaskTuple = Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)]


def _collect_unique_tasks(tasks: tuple[TaskSpec, ...]) -> dict[str, tuple[str, ...]]:
    """Index tasks by unique task_id and deduplicate their dependency tuples."""
    deps_map: dict[str, tuple[str, ...]] = {}
    for task in tasks:
        if task.task_id in deps_map:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        deps_map[task.task_id] = tuple(dict.fromkeys(task.depends_on))
    return deps_map


def _build_adjacency(
    deps_map: dict[str, tuple[str, ...]],
) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Validate dependency references and build forward adjacency and indegree maps."""
    dependents: dict[str, list[str]] = {tid: [] for tid in deps_map}
    indegree: dict[str, int] = {}
    for tid, deps in deps_map.items():
        for dep in deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected on task_id: {tid!r}")
            if dep not in deps_map:
                raise ValueError(f"Unknown dependency {dep!r} for task_id {tid!r}")
            dependents[dep].append(tid)
        indegree[tid] = len(deps)
    return dependents, indegree


def _run_kahn_sort(
    dependents: dict[str, list[str]],
    indegree: dict[str, int],
    max_steps: StepBudget,
) -> tuple[str, ...]:
    """Execute step-bounded lexicographic Kahn topological sort and detect cycles."""
    ready: list[str] = [tid for tid, deg in indegree.items() if deg == 0]
    heapq.heapify(ready)
    ordered: list[str] = []
    budget = LoopBudget(max_steps=max_steps)
    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        ordered.append(current)
        for nxt in dependents[current]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(ready, nxt)
    if len(ordered) != len(indegree):
        raise ValueError("Dependency cycle detected in task graph")
    return tuple(ordered)


def _compute_layer_count(
    ordered: tuple[str, ...],
    deps_map: dict[str, tuple[str, ...]],
) -> PositiveInt:
    """Compute critical-path node depth over the topological order."""
    depths: dict[str, int] = {}
    for tid in ordered:
        depths[tid] = 1 + max((depths[dep] for dep in deps_map[tid]), default=0)
    return max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(
    lambda tasks, result: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1
)
@jezz_callable
def compile_execution_plan(
    tasks: TaskTuple,
    *,
    max_steps: StepBudget = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn topological plan and critical-path depth."""
    deps_map = _collect_unique_tasks(tasks)
    dependents, indegree = _build_adjacency(deps_map)
    ordered = _run_kahn_sort(dependents, indegree, max_steps)
    layer_count = _compute_layer_count(ordered, deps_map)
    return ExecutionPlan(ordered_task_ids=ordered, layer_count=layer_count)

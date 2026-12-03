"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from jezz.guards import LoopBudget, jezz_callable
from pydantic import Field

from topo_planner.contracts import ExecutionPlan, MaxSteps, TaskSpec


def _collect_known_ids(tasks: tuple[TaskSpec, ...]) -> set[str]:
    """Collect unique task IDs and reject duplicates."""
    known_ids: set[str] = set()
    for task in tasks:
        if task.task_id in known_ids:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        known_ids.add(task.task_id)
    return known_ids


def _build_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, int], dict[str, list[str]], dict[str, tuple[str, ...]]]:
    """Validate task references and build adjacency and in-degree tables."""
    known_ids = _collect_known_ids(tasks)
    in_degree: dict[str, int] = {}
    dependents: dict[str, list[str]] = {tid: [] for tid in known_ids}
    deps_by_id: dict[str, tuple[str, ...]] = {}
    for task in tasks:
        unique_deps = tuple(dict.fromkeys(task.depends_on))
        deps_by_id[task.task_id] = unique_deps
        in_degree[task.task_id] = len(unique_deps)
        for dep_id in unique_deps:
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task_id: {task.task_id!r}")
            if dep_id not in known_ids:
                raise ValueError(f"Unknown dependency {dep_id!r} for task_id: {task.task_id!r}")
            dependents[dep_id].append(task.task_id)
    return in_degree, dependents, deps_by_id


def _run_kahn_sort(
    in_degree: dict[str, int],
    dependents: dict[str, list[str]],
    deps_by_id: dict[str, tuple[str, ...]],
    max_steps: int,
) -> tuple[tuple[str, ...], int]:
    """Execute step-bounded lexicographic Kahn sort and compute critical-path depth."""
    ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    budget = LoopBudget(max_steps=max_steps)
    ordered: list[str] = []
    depths: dict[str, int] = {}
    max_depth = 0
    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        deps = deps_by_id[current]
        depth = 1 if not deps else 1 + max(depths[d] for d in deps)
        depths[current] = depth
        max_depth = max(max_depth, depth)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready_heap, nxt)
    if len(ordered) != len(in_degree):
        raise ValueError("Dependency cycle detected in task graph.")
    return tuple(ordered), max_depth


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(
    lambda tasks, result: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1
)
@jezz_callable
def compile_execution_plan(
    tasks: Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)],
    *,
    max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn topological execution plan."""
    in_degree, dependents, deps_by_id = _build_graph(tasks)
    ordered_task_ids, layer_count = _run_kahn_sort(in_degree, dependents, deps_by_id, max_steps)
    return ExecutionPlan(ordered_task_ids=ordered_task_ids, layer_count=layer_count)

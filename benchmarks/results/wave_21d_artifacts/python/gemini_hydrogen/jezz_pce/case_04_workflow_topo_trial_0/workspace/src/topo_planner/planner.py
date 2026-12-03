"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

from __future__ import annotations

import heapq
from typing import Annotated

import icontract
from jezz.guards import LoopBudget, jezz_callable
from pydantic import Field

from topo_planner.contracts import ExecutionPlan, MaxStepsInt, TaskSpec


def _validate_task_deps(
    task_id: str,
    deps: tuple[str, ...],
    known: dict[str, TaskSpec],
) -> None:
    """Validate that task dependencies exist and contain no self-loops."""
    for dep in deps:
        if dep == task_id:
            raise ValueError(f"Self-loop detected on task '{task_id}'")
        if dep not in known:
            raise ValueError(f"Unknown dependency '{dep}' for task '{task_id}'")


def _build_task_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, list[str]], dict[str, int], dict[str, tuple[str, ...]]]:
    """Build adjacency, indegree, and deduplicated dependency maps for tasks."""
    by_id: dict[str, TaskSpec] = {}
    for spec in tasks:
        if spec.task_id in by_id:
            raise ValueError(f"Duplicate task_id: '{spec.task_id}'")
        by_id[spec.task_id] = spec

    dependents: dict[str, list[str]] = {tid: [] for tid in by_id}
    indegree: dict[str, int] = {}
    deps_map: dict[str, tuple[str, ...]] = {}
    for spec in tasks:
        unique_deps = tuple(dict.fromkeys(spec.depends_on))
        _validate_task_deps(spec.task_id, unique_deps, by_id)
        deps_map[spec.task_id] = unique_deps
        indegree[spec.task_id] = len(unique_deps)
        for dep in unique_deps:
            dependents[dep].append(spec.task_id)
    return dependents, indegree, deps_map


def _run_kahn_with_depth(
    dependents: dict[str, list[str]],
    indegree: dict[str, int],
    deps_map: dict[str, tuple[str, ...]],
    max_steps: int,
) -> tuple[tuple[str, ...], int]:
    """Execute step-bounded lexicographic Kahn sort and compute critical-path depth."""
    ready: list[str] = [tid for tid, deg in indegree.items() if deg == 0]
    heapq.heapify(ready)
    ordered: list[str] = []
    depth: dict[str, int] = {}
    budget = LoopBudget(max_steps=max_steps)

    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        ordered.append(current)
        cur_deps = deps_map[current]
        depth[current] = 1 if not cur_deps else 1 + max(depth[d] for d in cur_deps)
        for nxt in dependents[current]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(ready, nxt)

    if len(ordered) != len(indegree):
        raise ValueError("Dependency cycle detected in task graph")
    return tuple(ordered), max(depth.values())


@icontract.require(lambda tasks: len(tasks) >= 1, "tasks must not be empty")
@icontract.require(
    lambda max_steps: 1 <= max_steps <= 1_000_000,
    "max_steps must be between 1 and 1_000_000",
)
@icontract.ensure(
    lambda result, tasks: len(result.ordered_task_ids) == len(tasks),
    "ordered_task_ids length must match input tasks length",
)
@icontract.ensure(
    lambda result, tasks: 1 <= result.layer_count <= len(tasks),
    "layer_count must be within [1, len(tasks)]",
)
@jezz_callable
def compile_execution_plan(
    tasks: Annotated[tuple[TaskSpec, ...], Field(min_length=1)],
    *, max_steps: MaxStepsInt = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic lexicographic Kahn execution plan with cycle and budget checks."""
    dependents, indegree, deps_map = _build_task_graph(tasks)
    ordered_ids, layer_count = _run_kahn_with_depth(
        dependents, indegree, deps_map, max_steps
    )
    return ExecutionPlan(ordered_task_ids=ordered_ids, layer_count=layer_count)

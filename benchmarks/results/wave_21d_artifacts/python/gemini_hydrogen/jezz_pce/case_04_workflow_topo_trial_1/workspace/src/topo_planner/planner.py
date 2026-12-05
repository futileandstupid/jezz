"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from jezz.guards import LoopBudget, jezz_callable
from pydantic import Field

from topo_planner.contracts import ExecutionPlan, StepBudget, TaskSpec

type TaskSpecs = Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)]


def _build_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, tuple[str, ...]], dict[str, list[str]], dict[str, int]]:
    """Validate task uniqueness/references and construct adjacency and indegree maps."""
    deps_map: dict[str, tuple[str, ...]] = {}
    for task in tasks:
        if task.task_id in deps_map:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        deps_map[task.task_id] = tuple(dict.fromkeys(task.depends_on))

    children: dict[str, list[str]] = {tid: [] for tid in deps_map}
    indegree: dict[str, int] = {}
    for tid, deps in deps_map.items():
        for dep in deps:
            if dep not in deps_map:
                raise ValueError(f"Task {tid!r} depends on unknown task_id {dep!r}")
            if dep == tid:
                raise ValueError(f"Task {tid!r} has a self-loop dependency")
            children[dep].append(tid)
        indegree[tid] = len(deps)
    return deps_map, children, indegree


def _run_kahn_traversal(
    deps_map: dict[str, tuple[str, ...]],
    children: dict[str, list[str]],
    indegree: dict[str, int],
    *,
    max_steps: StepBudget,
) -> tuple[tuple[str, ...], int]:
    """Execute lexicographic Kahn traversal within max_steps and compute critical-path depth."""
    ready: list[str] = [tid for tid, deg in indegree.items() if deg == 0]
    heapq.heapify(ready)
    depths: dict[str, int] = {}
    order: list[str] = []
    budget = LoopBudget(max_steps=max_steps)
    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        order.append(current)
        cur_deps = deps_map[current]
        depths[current] = 1 if not cur_deps else 1 + max(depths[d] for d in cur_deps)
        for child in children[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, child)
    if len(order) != len(deps_map):
        raise ValueError("Dependency cycle detected in task graph")
    return tuple(order), max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1)
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000)
@icontract.ensure(
    lambda tasks, result: (
        len(result.ordered_task_ids) == len(tasks)
        and 1 <= result.layer_count <= len(tasks)
    )
)
@jezz_callable
def compile_execution_plan(
    tasks: TaskSpecs,
    *,
    max_steps: StepBudget = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn topological execution plan."""
    deps_map, children, indegree = _build_graph(tasks)
    ordered_ids, layer_count = _run_kahn_traversal(
        deps_map,
        children,
        indegree,
        max_steps=max_steps,
    )
    return ExecutionPlan(ordered_task_ids=ordered_ids, layer_count=layer_count)

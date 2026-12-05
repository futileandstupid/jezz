"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq
from typing import Annotated

import icontract
from pydantic import Field

from jezz.guards import LoopBudget, PositiveInt, jezz_callable
from topo_planner.contracts import ExecutionPlan, MaxSteps, TaskId, TaskSpec

type NonEmptyTasks = Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)]


def _index_tasks(tasks: tuple[TaskSpec, ...]) -> dict[TaskId, TaskSpec]:
    """Build a unique task_id lookup map, rejecting duplicates."""
    spec_map: dict[TaskId, TaskSpec] = {}
    for spec in tasks:
        if spec.task_id in spec_map:
            raise ValueError(f"Duplicate task_id: {spec.task_id!r}")
        spec_map[spec.task_id] = spec
    return spec_map


def _build_dependency_graph(
    tasks: tuple[TaskSpec, ...],
    spec_map: dict[TaskId, TaskSpec],
) -> tuple[dict[TaskId, list[TaskId]], dict[TaskId, int]]:
    """Validate references and construct adjacency lists and in-degrees."""
    dependents: dict[TaskId, list[TaskId]] = {spec.task_id: [] for spec in tasks}
    in_degree: dict[TaskId, int] = {}
    for spec in tasks:
        unique_deps = set(spec.depends_on)
        if spec.task_id in unique_deps:
            raise ValueError(f"Self-loop detected on task_id: {spec.task_id!r}")
        unknown = unique_deps - spec_map.keys()
        if unknown:
            missing = sorted(unknown)[0]
            raise ValueError(f"Unknown dependency {missing!r} for task {spec.task_id!r}")
        in_degree[spec.task_id] = len(unique_deps)
        for dep in unique_deps:
            dependents[dep].append(spec.task_id)
    return dependents, in_degree


def _run_kahn(
    dependents: dict[TaskId, list[TaskId]],
    in_degree: dict[TaskId, int],
    max_steps: MaxSteps,
) -> tuple[TaskId, ...]:
    """Execute step-bounded lexicographic Kahn topological sort."""
    ready: list[TaskId] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready)
    ordered: list[TaskId] = []
    budget = LoopBudget(max_steps=max_steps)
    while ready:
        budget.tick()
        current = heapq.heappop(ready)
        ordered.append(current)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready, nxt)
    if len(ordered) != len(in_degree):
        raise ValueError("Dependency cycle detected in task graph")
    return tuple(ordered)


def _compute_layer_count(
    ordered: tuple[TaskId, ...],
    spec_map: dict[TaskId, TaskSpec],
) -> PositiveInt:
    """Compute critical-path node depth iteratively in topological order."""
    depths: dict[TaskId, int] = {}
    max_depth = 1
    for tid in ordered:
        deps = spec_map[tid].depends_on
        depth = 1 if not deps else 1 + max(depths[dep] for dep in deps)
        depths[tid] = depth
        if depth > max_depth:
            max_depth = depth
    return max_depth


@icontract.require(lambda tasks: len(tasks) >= 1, "tasks must not be empty")
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000, "max_steps must be in 1..1_000_000")
@icontract.ensure(
    lambda result, tasks: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1,
    "ExecutionPlan must cover all tasks with positive layer_count",
)
@jezz_callable
def compile_execution_plan(
    tasks: NonEmptyTasks,
    *,
    max_steps: MaxSteps = 10_000,
) -> ExecutionPlan:
    """Compile a step-bounded lexicographic Kahn execution plan and critical-path depth."""
    spec_map = _index_tasks(tasks)
    dependents, in_degree = _build_dependency_graph(tasks, spec_map)
    ordered = _run_kahn(dependents, in_degree, max_steps)
    layer_count = _compute_layer_count(ordered, spec_map)
    return ExecutionPlan(ordered_task_ids=ordered, layer_count=layer_count)

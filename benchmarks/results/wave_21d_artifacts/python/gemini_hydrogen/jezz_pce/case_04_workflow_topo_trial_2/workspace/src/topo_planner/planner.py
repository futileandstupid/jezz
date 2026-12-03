"""Step-bounded lexicographic Kahn topological planner with cycle detection."""

import heapq

import icontract

from jezz.guards import LoopBudget, jezz_callable
from topo_planner.contracts import ExecutionPlan, StepBudget, TaskSpec


def _build_dependency_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, tuple[str, ...]], dict[str, list[str]], dict[str, int]]:
    """Validate task IDs and dependency references, returning adjacency and in-degree maps."""
    deps_by_id: dict[str, tuple[str, ...]] = {}
    for task in tasks:
        if task.task_id in deps_by_id:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        deps_by_id[task.task_id] = tuple(dict.fromkeys(task.depends_on))

    dependents: dict[str, list[str]] = {tid: [] for tid in deps_by_id}
    in_degree: dict[str, int] = {}
    for tid, deps in deps_by_id.items():
        for dep in deps:
            if dep == tid:
                raise ValueError(f"Self-loop detected on task_id: {tid!r}")
            if dep not in deps_by_id:
                raise ValueError(f"Task {tid!r} references unknown dependency {dep!r}")
            dependents[dep].append(tid)
        in_degree[tid] = len(deps)

    return deps_by_id, dependents, in_degree


def _run_kahn_schedule(
    deps_by_id: dict[str, tuple[str, ...]],
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    *,
    max_steps: int,
) -> tuple[tuple[str, ...], int]:
    """Execute step-bounded lexicographic Kahn sorting and critical-path depth calculation."""
    budget = LoopBudget(max_steps=max_steps)
    ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    ordered: list[str] = []
    depths: dict[str, int] = {}

    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        depths[current] = 1 + max((depths[d] for d in deps_by_id[current]), default=0)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready_heap, nxt)

    if len(ordered) != len(deps_by_id):
        raise ValueError(
            f"Dependency cycle detected involving {len(deps_by_id) - len(ordered)} task(s)."
        )

    return tuple(ordered), max(depths.values())


@icontract.require(lambda tasks: len(tasks) >= 1, "tasks must not be empty")
@icontract.require(lambda max_steps: 1 <= max_steps <= 1_000_000, "max_steps must be in 1..1_000_000")
@icontract.ensure(
    lambda tasks, result: len(result.ordered_task_ids) == len(tasks) and result.layer_count >= 1,
    "ExecutionPlan must schedule every task with positive layer_count",
)
@jezz_callable
def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: StepBudget = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic lexicographic Kahn execution plan with cycle detection."""
    deps_by_id, dependents, in_degree = _build_dependency_graph(tasks)
    ordered_task_ids, layer_count = _run_kahn_schedule(
        deps_by_id,
        dependents,
        in_degree,
        max_steps=max_steps,
    )
    return ExecutionPlan(ordered_task_ids=ordered_task_ids, layer_count=layer_count)

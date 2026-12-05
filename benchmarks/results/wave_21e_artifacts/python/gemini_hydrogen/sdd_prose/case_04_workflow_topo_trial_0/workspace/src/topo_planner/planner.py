"""Deterministic DAG topological planner with bounded step execution."""

import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_MAX_STEPS = 1
_MAX_MAX_STEPS = 1_000_000


class _StepBudget:
    """Tracks bounded loop iterations and aborts with ValueError when exceeded."""

    def __init__(self, max_steps: int) -> None:
        self._max_steps = max_steps
        self._steps = 0

    def tick(self, count: int = 1) -> None:
        self._steps += count
        if self._steps > self._max_steps:
            raise ValueError(
                f"Execution exceeded max_steps limit ({self._max_steps})"
            )


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    if (
        isinstance(max_steps, bool)
        or not isinstance(max_steps, int)
        or not (_MIN_MAX_STEPS <= max_steps <= _MAX_MAX_STEPS)
    ):
        raise ValueError(
            f"max_steps must be an integer between {_MIN_MAX_STEPS} and {_MAX_MAX_STEPS}"
        )
    if len(tasks) == 0:
        raise ValueError("tasks must not be empty")


def _build_graph(
    tasks: tuple[TaskSpec, ...],
    budget: _StepBudget,
) -> tuple[
    set[str],
    dict[str, list[str]],
    dict[str, int],
    dict[str, tuple[str, ...]],
]:
    task_ids: set[str] = set()
    for task in tasks:
        budget.tick()
        if task.task_id in task_ids:
            raise ValueError(f"Duplicate task_id detected: {task.task_id!r}")
        task_ids.add(task.task_id)

    dependents: dict[str, list[str]] = {tid: [] for tid in task_ids}
    in_degree: dict[str, int] = {tid: 0 for tid in task_ids}
    deduped_deps: dict[str, tuple[str, ...]] = {}

    for task in tasks:
        budget.tick()
        for dep_id in task.depends_on:
            budget.tick()
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected for task {task.task_id!r}")
            if dep_id not in task_ids:
                raise ValueError(
                    f"Task {task.task_id!r} depends on unknown task {dep_id!r}"
                )
        unique_deps = tuple(dict.fromkeys(task.depends_on))
        deduped_deps[task.task_id] = unique_deps
        for dep_id in unique_deps:
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    return task_ids, dependents, in_degree, deduped_deps


def _topological_sort(
    task_ids: set[str],
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    budget: _StepBudget,
) -> tuple[str, ...]:
    ready_heap = [tid for tid in task_ids if in_degree[tid] == 0]
    heapq.heapify(ready_heap)
    ordered: list[str] = []

    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        for dependent in dependents[current]:
            budget.tick()
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                heapq.heappush(ready_heap, dependent)

    if len(ordered) != len(task_ids):
        raise ValueError("Cycle detected in task dependency graph")

    return tuple(ordered)


def _compute_layer_count(
    ordered_task_ids: tuple[str, ...],
    deduped_deps: dict[str, tuple[str, ...]],
    budget: _StepBudget,
) -> int:
    depths: dict[str, int] = {}
    for tid in ordered_task_ids:
        budget.tick()
        deps = deduped_deps[tid]
        if not deps:
            depths[tid] = 1
        else:
            depths[tid] = 1 + max(depths[d] for d in deps)
    return max(depths.values())


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,  
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Validate task DAG, compute lexicographically smallest Kahn order and depth."""
    _validate_inputs(tasks, max_steps)
    budget = _StepBudget(max_steps)
    task_ids, dependents, in_degree, deduped_deps = _build_graph(tasks, budget)
    ordered_task_ids = _topological_sort(task_ids, dependents, in_degree, budget)
    layer_count = _compute_layer_count(ordered_task_ids, deduped_deps, budget)
    return ExecutionPlan(
        ordered_task_ids=ordered_task_ids,
        layer_count=layer_count,
    )

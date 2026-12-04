import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

_MIN_MAX_STEPS: int = 1
_MAX_MAX_STEPS: int = 1_000_000


def _validate_inputs(tasks: tuple[TaskSpec, ...], max_steps: int) -> None:
    """Validate top-level planner input bounds and non-empty task tuple."""
    if max_steps < _MIN_MAX_STEPS or max_steps > _MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {_MIN_MAX_STEPS} and {_MAX_MAX_STEPS}, got {max_steps}"
        )
    if not tasks:
        raise ValueError("tasks must not be empty")


def _build_graph(
    tasks: tuple[TaskSpec, ...],
) -> tuple[dict[str, tuple[str, ...]], dict[str, list[str]], dict[str, int]]:
    """Validate task IDs and dependencies and build adjacency and in-degree maps."""
    defined_ids: set[str] = set()
    for task in tasks:
        if task.task_id in defined_ids:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        defined_ids.add(task.task_id)

    deps_by_task: dict[str, tuple[str, ...]] = {}
    dependents: dict[str, list[str]] = {tid: [] for tid in defined_ids}
    in_degree: dict[str, int] = {}

    for task in tasks:
        unique_deps = tuple(dict.fromkeys(task.depends_on))
        for dep_id in unique_deps:
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected on task_id: {task.task_id!r}")
            if dep_id not in defined_ids:
                raise ValueError(
                    f"Unknown dependency {dep_id!r} referenced by task {task.task_id!r}"
                )
            dependents[dep_id].append(task.task_id)
        deps_by_task[task.task_id] = unique_deps
        in_degree[task.task_id] = len(unique_deps)

    return deps_by_task, dependents, in_degree


def _run_kahn_sort(
    deps_by_task: dict[str, tuple[str, ...]],
    dependents: dict[str, list[str]],
    in_degree: dict[str, int],
    max_steps: int,
) -> ExecutionPlan:
    """Run bounded lexicographical Kahn topological sort and iterative depth calculation."""
    ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)

    ordered: list[str] = []
    depth: dict[str, int] = {}
    max_depth: int = 0
    steps: int = 0

    while ready_heap:
        steps += 1
        if steps > max_steps:
            raise ValueError(f"Execution planning exceeded max_steps ({max_steps})")

        current = heapq.heappop(ready_heap)
        ordered.append(current)

        upstream = deps_by_task[current]
        node_depth = 1 if not upstream else 1 + max(depth[d] for d in upstream)
        depth[current] = node_depth
        if node_depth > max_depth:
            max_depth = node_depth

        for downstream in dependents[current]:
            in_degree[downstream] -= 1
            if in_degree[downstream] == 0:
                heapq.heappush(ready_heap, downstream)

    if len(ordered) != len(in_degree):
        cycle_nodes = sorted(tid for tid, deg in in_degree.items() if deg > 0)
        raise ValueError(f"Cycle detected in task dependency graph involving: {cycle_nodes}")

    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic, lexicographically smallest topological execution plan."""
    _validate_inputs(tasks, max_steps)
    deps_by_task, dependents, in_degree = _build_graph(tasks)
    return _run_kahn_sort(deps_by_task, dependents, in_degree, max_steps)

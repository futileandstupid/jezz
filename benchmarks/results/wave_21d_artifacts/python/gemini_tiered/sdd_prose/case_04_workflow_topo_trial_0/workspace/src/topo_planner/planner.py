import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000


def _validate_max_steps(max_steps: object) -> int:
    """Validate that max_steps is a non-boolean integer within [1, 1_000_000]."""
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise ValueError(
            f"max_steps must be an int between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, "
            f"got {type(max_steps).__name__}"
        )
    if max_steps < MIN_MAX_STEPS or max_steps > MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps}"
        )
    return max_steps


def _consume_step(steps: int, max_steps: int) -> int:
    """Increment the execution step counter and abort if max_steps is exceeded."""
    steps += 1
    if steps > max_steps:
        raise ValueError(f"Execution exceeded max_steps limit ({max_steps})")
    return steps


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = 10_000,
) -> ExecutionPlan:
    """Compile a deterministic, bounded topological execution plan for a task DAG."""
    validated_max_steps = _validate_max_steps(max_steps)
    if len(tasks) == 0:
        raise ValueError("tasks must contain at least one TaskSpec")

    steps = 0
    known_ids: set[str] = set()
    dependents: dict[str, list[str]] = {}
    in_degree: dict[str, int] = {}
    depth: dict[str, int] = {}

    for task in tasks:
        steps = _consume_step(steps, validated_max_steps)
        if task.task_id in known_ids:
            raise ValueError(f"Duplicate task_id: {task.task_id!r}")
        known_ids.add(task.task_id)
        dependents[task.task_id] = []
        in_degree[task.task_id] = 0
        depth[task.task_id] = 1

    for task in tasks:
        seen_deps: set[str] = set()
        for dep_id in task.depends_on:
            steps = _consume_step(steps, validated_max_steps)
            if dep_id == task.task_id:
                raise ValueError(f"Self-loop detected for task_id: {task.task_id!r}")
            if dep_id not in known_ids:
                raise ValueError(
                    f"Unknown dependency {dep_id!r} referenced by task {task.task_id!r}"
                )
            if dep_id in seen_deps:
                continue
            seen_deps.add(dep_id)
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    ready_heap: list[str] = [tid for tid, deg in in_degree.items() if deg == 0]
    heapq.heapify(ready_heap)
    ordered: list[str] = []
    layer_count = 1

    while ready_heap:
        steps = _consume_step(steps, validated_max_steps)
        current_id = heapq.heappop(ready_heap)
        ordered.append(current_id)
        current_depth = depth[current_id]
        if current_depth > layer_count:
            layer_count = current_depth

        for next_id in dependents[current_id]:
            steps = _consume_step(steps, validated_max_steps)
            candidate_depth = current_depth + 1
            if candidate_depth > depth[next_id]:
                depth[next_id] = candidate_depth
            in_degree[next_id] -= 1
            if in_degree[next_id] == 0:
                heapq.heappush(ready_heap, next_id)

    if len(ordered) != len(tasks):
        unresolved = sorted(tid for tid, deg in in_degree.items() if deg > 0)
        raise ValueError(
            "Cycle detected in task dependencies; unresolved tasks: "
            + ", ".join(unresolved)
        )

    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=layer_count)

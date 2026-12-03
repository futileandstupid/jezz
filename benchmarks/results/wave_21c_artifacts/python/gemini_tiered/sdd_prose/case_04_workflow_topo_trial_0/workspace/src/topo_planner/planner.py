import heapq

from topo_planner.contracts import ExecutionPlan, TaskSpec

MIN_MAX_STEPS: int = 1
MAX_MAX_STEPS: int = 1_000_000
DEFAULT_MAX_STEPS: int = 10_000


class _StepBudget:
    """Tracks loop iterations and aborts with ValueError if max_steps is exceeded."""

    __slots__ = ("_limit", "_used")

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._used = 0

    def tick(self) -> None:
        self._used += 1
        if self._used > self._limit:
            raise ValueError(
                f"Execution aborted: loop iterations exceeded max_steps limit ({self._limit})."
            )


def compile_execution_plan(
    tasks: tuple[TaskSpec, ...],
    *,
    max_steps: int = DEFAULT_MAX_STEPS,
) -> ExecutionPlan:
    """Compile a deterministic, cycle-free execution plan and critical-path depth."""
    # Phase 1: Input & parameter validation
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise ValueError(
            f"max_steps must be an int in [{MIN_MAX_STEPS}, {MAX_MAX_STEPS}], got {type(max_steps).__name__}."
        )
    if max_steps < MIN_MAX_STEPS or max_steps > MAX_MAX_STEPS:
        raise ValueError(
            f"max_steps must be between {MIN_MAX_STEPS} and {MAX_MAX_STEPS}, got {max_steps}."
        )
    if len(tasks) == 0:
        raise ValueError("tasks must contain at least one TaskSpec.")

    budget = _StepBudget(max_steps)

    # Phase 2: Node registration & duplicate detection
    in_degree: dict[str, int] = {}
    dependents: dict[str, list[str]] = {}
    depth: dict[str, int] = {}

    for task in tasks:
        budget.tick()
        if task.task_id in in_degree:
            raise ValueError(f"Duplicate task_id detected: {task.task_id!r}.")
        in_degree[task.task_id] = 0
        dependents[task.task_id] = []
        depth[task.task_id] = 1

    # Phase 3: Dependency validation, deduplication & adjacency construction
    for task in tasks:
        budget.tick()
        seen_deps: set[str] = set()
        for dep_id in task.depends_on:
            budget.tick()
            if dep_id == task.task_id:
                raise ValueError(
                    f"Self-loop detected: task {task.task_id!r} cannot depend on itself."
                )
            if dep_id not in in_degree:
                raise ValueError(
                    f"Unknown dependency {dep_id!r} referenced by task {task.task_id!r}."
                )
            if dep_id in seen_deps:
                continue
            seen_deps.add(dep_id)
            dependents[dep_id].append(task.task_id)
            in_degree[task.task_id] += 1

    # Phase 4: Min-heap initialization
    ready_heap: list[str] = []
    for task_id, degree in in_degree.items():
        budget.tick()
        if degree == 0:
            ready_heap.append(task_id)
    heapq.heapify(ready_heap)

    # Phase 5: Kahn's min-heap traversal & iterative critical-path depth
    ordered: list[str] = []
    max_depth = 1

    while ready_heap:
        budget.tick()
        current = heapq.heappop(ready_heap)
        ordered.append(current)
        current_depth = depth[current]
        if current_depth > max_depth:
            max_depth = current_depth

        for dependent_id in dependents[current]:
            budget.tick()
            candidate_depth = current_depth + 1
            if candidate_depth > depth[dependent_id]:
                depth[dependent_id] = candidate_depth
            in_degree[dependent_id] -= 1
            if in_degree[dependent_id] == 0:
                heapq.heappush(ready_heap, dependent_id)

    # Phase 6: Cycle detection & plan construction
    if len(ordered) != len(tasks):
        raise ValueError("Cycle detected in task dependency graph.")

    return ExecutionPlan(ordered_task_ids=tuple(ordered), layer_count=max_depth)

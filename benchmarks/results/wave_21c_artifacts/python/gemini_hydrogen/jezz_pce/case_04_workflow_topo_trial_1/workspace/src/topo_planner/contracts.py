"""Data contracts for the step-bounded lexicographic topological planner."""

from typing import Annotated

from pydantic import BaseModel, Field

from jezz.guards import STRICT_FROZEN_CONFIG, PositiveInt

type TaskIdStr = Annotated[str, Field(min_length=1, max_length=128)]
type TaskDependencyTuple = Annotated[tuple[TaskIdStr, ...], Field(min_length=0, max_length=128)]
type OrderedTaskIdsTuple = Annotated[tuple[TaskIdStr, ...], Field(min_length=1, max_length=1_000_000)]
type MaxStepsInt = Annotated[int, Field(ge=1, le=1_000_000)]


class TaskSpec(BaseModel):
    """Immutable specification of a single task node and its direct dependencies."""

    model_config = STRICT_FROZEN_CONFIG
    task_id: TaskIdStr
    depends_on: TaskDependencyTuple = ()


class ExecutionPlan(BaseModel):
    """Immutable topological execution plan with critical-path layer depth."""

    model_config = STRICT_FROZEN_CONFIG
    ordered_task_ids: OrderedTaskIdsTuple
    layer_count: PositiveInt


type TaskSpecTuple = Annotated[tuple[TaskSpec, ...], Field(min_length=1, max_length=1_000_000)]

"""Data contracts for the step-bounded lexicographic Kahn topological planner."""

from typing import Annotated

from jezz.guards import STRICT_FROZEN_CONFIG, PositiveInt
from pydantic import BaseModel, Field

type TaskId = Annotated[str, Field(min_length=1, max_length=128)]
type DependencyTuple = Annotated[tuple[TaskId, ...], Field(min_length=0, max_length=128)]
type OrderedTaskIds = Annotated[tuple[TaskId, ...], Field(min_length=1, max_length=1_000_000)]
type MaxSteps = Annotated[int, Field(ge=1, le=1_000_000)]


class TaskSpec(BaseModel):
    """Specification of a single task node and its direct upstream dependencies."""

    model_config = STRICT_FROZEN_CONFIG

    task_id: TaskId
    depends_on: DependencyTuple = ()


type TaskSpecTuple = Annotated[tuple[TaskSpec, ...], Field(min_length=0, max_length=1_000_000)]


class ExecutionPlan(BaseModel):
    """Compiled lexicographic topological execution plan and critical-path depth."""

    model_config = STRICT_FROZEN_CONFIG

    ordered_task_ids: OrderedTaskIds
    layer_count: PositiveInt


__all__ = [
    "DependencyTuple",
    "ExecutionPlan",
    "MaxSteps",
    "OrderedTaskIds",
    "TaskId",
    "TaskSpec",
    "TaskSpecTuple",
]

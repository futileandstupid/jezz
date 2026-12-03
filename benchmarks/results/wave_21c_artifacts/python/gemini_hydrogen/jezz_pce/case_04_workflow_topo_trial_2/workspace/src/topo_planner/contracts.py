from typing import Annotated

from pydantic import BaseModel, Field

from jezz.guards import STRICT_FROZEN_CONFIG, PositiveInt

type TaskId = Annotated[str, Field(min_length=1, max_length=128)]
type MaxSteps = Annotated[int, Field(ge=1, le=1_000_000)]


class TaskSpec(BaseModel):
    """Specification of a single task and its prerequisite task IDs."""

    model_config = STRICT_FROZEN_CONFIG
    task_id: TaskId
    depends_on: Annotated[tuple[TaskId, ...], Field(max_length=128)] = ()


class ExecutionPlan(BaseModel):
    """Compiled topological execution order and critical-path layer depth."""

    model_config = STRICT_FROZEN_CONFIG
    ordered_task_ids: Annotated[tuple[TaskId, ...], Field(min_length=1, max_length=1_000_000)]
    layer_count: PositiveInt

"""Data contracts for the step-bounded lexicographic Kahn topological planner."""

from __future__ import annotations

from typing import Annotated

from jezz.guards import STRICT_FROZEN_CONFIG, PositiveInt
from pydantic import BaseModel, Field

type TaskIdStr = Annotated[str, Field(min_length=1, max_length=128)]
type DependsOnTuple = Annotated[tuple[TaskIdStr, ...], Field(min_length=0, max_length=128)]
type OrderedTaskIdsTuple = Annotated[tuple[TaskIdStr, ...], Field(min_length=1)]
type MaxStepsInt = Annotated[int, Field(ge=1, le=1_000_000)]


class TaskSpec(BaseModel):
    """Specification of a single task node and its direct dependency task IDs."""

    model_config = STRICT_FROZEN_CONFIG

    task_id: TaskIdStr
    depends_on: DependsOnTuple = ()


class ExecutionPlan(BaseModel):
    """Compiled lexicographic topological execution order and critical-path depth."""

    model_config = STRICT_FROZEN_CONFIG

    ordered_task_ids: OrderedTaskIdsTuple
    layer_count: PositiveInt

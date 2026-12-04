"""Pydantic data contracts for topo_planner."""

from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification for a task node and its upstream dependencies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), min_length=0, max_length=128)


class ExecutionPlan(BaseModel):
    """Compiled topological execution order and critical-path layer count."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)

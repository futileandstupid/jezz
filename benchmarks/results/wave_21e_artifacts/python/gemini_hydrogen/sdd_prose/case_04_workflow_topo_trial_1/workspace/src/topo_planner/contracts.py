"""Pydantic data contracts for topological task planning."""

from pydantic import BaseModel, ConfigDict, Field


class TaskSpec(BaseModel):
    """Immutable specification for a single task node and its dependencies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1, max_length=128)
    depends_on: tuple[str, ...] = Field(default=(), max_length=128)


class ExecutionPlan(BaseModel):
    """Immutable compiled execution plan with deterministic ordering and depth."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ordered_task_ids: tuple[str, ...]
    layer_count: int = Field(ge=1)

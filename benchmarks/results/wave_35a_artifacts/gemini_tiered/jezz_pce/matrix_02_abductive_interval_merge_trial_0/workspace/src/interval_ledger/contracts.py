"""Data contracts for billing interval coalescing."""

from typing import Self

from pydantic import BaseModel, model_validator

from jezz.guards import STRICT_FROZEN_CONFIG, BoundedInt, NonNegativeInt


class BillingSpan(BaseModel):
    """Immutable billing interval with non-negative second bounds and signed cent charge."""

    model_config = STRICT_FROZEN_CONFIG

    start_sec: NonNegativeInt
    end_sec: NonNegativeInt
    charge_cents: BoundedInt

    @model_validator(mode="after")
    def _validate_interval_order(self) -> Self:
        """Reject reversed billing intervals where end_sec precedes start_sec."""
        if self.end_sec < self.start_sec:
            msg = f"BillingSpan end_sec ({self.end_sec}) must be >= start_sec ({self.start_sec})"
            raise ValueError(msg)
        return self

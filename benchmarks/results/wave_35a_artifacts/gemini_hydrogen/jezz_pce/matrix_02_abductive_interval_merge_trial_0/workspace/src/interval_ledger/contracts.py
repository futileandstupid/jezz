"""Data contracts for the interval_ledger package."""

from typing import Self

from pydantic import BaseModel, model_validator

from jezz.guards import STRICT_FROZEN_CONFIG, BoundedInt, NonNegativeInt


class BillingSpan(BaseModel):
    """Immutable billing interval with non-negative bounds and integer cents charge."""

    model_config = STRICT_FROZEN_CONFIG

    start_sec: NonNegativeInt
    end_sec: NonNegativeInt
    charge_cents: BoundedInt

    @model_validator(mode="after")
    def _validate_bounds(self) -> Self:
        if self.end_sec < self.start_sec:
            raise ValueError(
                f"Reversed billing span: end_sec ({self.end_sec}) < start_sec ({self.start_sec})"
            )
        return self

"""Domain contracts and invariants for the Escrow Finite State Machine."""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator


class EscrowState(StrEnum):
    """Lifecycle states of an escrow account."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported event actions for an escrow account."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


class EscrowEvent(BaseModel):
    """Immutable command event applied to an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: StrictStr = Field(min_length=1)
    action: ActionKind
    amount_cents: StrictInt = Field(default=0, ge=0)


class EscrowLedger(BaseModel):
    """Immutable escrow ledger enforcing exact integer cent conservation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: StrictInt = Field(gt=0)
    held_cents: StrictInt = Field(ge=0)
    released_cents: StrictInt = Field(ge=0)
    refunded_cents: StrictInt = Field(ge=0)
    state: EscrowState
    applied_event_ids: tuple[StrictStr, ...] = ()

    @model_validator(mode="after")
    def _validate_conservation(self) -> Self:
        """Ensure held + released + refunded equals principal in exact integer cents."""
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Conservation invariant violated: held({self.held_cents}) + "
                f"released({self.released_cents}) + refunded({self.refunded_cents}) "
                f"!= principal({self.principal_cents})"
            )
        return self

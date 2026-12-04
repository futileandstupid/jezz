from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator


class EscrowState(StrEnum):
    """Lifecycle states for an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported state-transition actions on an escrow ledger."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


class EscrowEvent(BaseModel):
    """Immutable command event applied to an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1)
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
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_conservation_of_funds(self) -> "EscrowLedger":
        """Ensure held, released, and refunded cents sum to principal_cents."""
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                f"Conservation of funds violated: held ({self.held_cents}) + "
                f"released ({self.released_cents}) + refunded ({self.refunded_cents}) "
                f"= {total_cents} != principal ({self.principal_cents})."
            )
        return self

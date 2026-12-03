"""Domain enums and immutable Pydantic v2 contracts for escrow_fsm."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Permitted event action kinds for an escrow ledger."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


class EscrowEvent(BaseModel):
    """Immutable event targeting an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1)
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0, strict=True)


class EscrowLedger(BaseModel):
    """Immutable escrow ledger state enforcing exact integer cent conservation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: int = Field(gt=0, strict=True)
    held_cents: int = Field(ge=0, strict=True)
    released_cents: int = Field(ge=0, strict=True)
    refunded_cents: int = Field(ge=0, strict=True)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_conservation_invariant(self) -> EscrowLedger:
        """Ensure held + released + refunded cents strictly equal principal_cents."""
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            raise ValueError(
                "Cent conservation invariant violated: "
                f"held ({self.held_cents}) + released ({self.released_cents}) + "
                f"refunded ({self.refunded_cents}) = {total_cents} != "
                f"principal ({self.principal_cents})"
            )
        return self

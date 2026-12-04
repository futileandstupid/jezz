from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported escrow state-transition actions."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


class EscrowEvent(BaseModel):
    """Immutable event requesting a transition on an escrow ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    action: ActionKind
    amount_cents: int = Field(default=0, ge=0, strict=True)

    @field_validator("event_id")
    @classmethod
    def _validate_event_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("event_id must be a non-empty, non-whitespace string")
        return value


class EscrowLedger(BaseModel):
    """Immutable escrow ledger enforcing exact integer cent conservation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_cents: int = Field(gt=0, strict=True)
    held_cents: int = Field(ge=0, strict=True)
    released_cents: int = Field(ge=0, strict=True)
    refunded_cents: int = Field(ge=0, strict=True)
    state: EscrowState
    applied_event_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_invariants(self) -> EscrowLedger:
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Cent conservation violated: held ({self.held_cents}) + "
                f"released ({self.released_cents}) + refunded ({self.refunded_cents}) "
                f"= {total} != principal ({self.principal_cents})"
            )
        is_closed = self.state == EscrowState.CLOSED
        is_zero_held = self.held_cents == 0
        if is_closed != is_zero_held:
            raise ValueError(
                f"State invariant violated: state={self.state!r} is inconsistent "
                f"with held_cents={self.held_cents}"
            )
        return self

"""Data contracts for the escrow milestone finite state machine."""

from enum import StrEnum
from typing import Annotated, Self

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
)
from pydantic import BaseModel, Field, model_validator

type AppliedEventIds = Annotated[tuple[IdentifierStr, ...], Field(max_length=65_536)]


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
    """Immutable command event applied to an escrow ledger."""

    model_config = STRICT_FROZEN_CONFIG

    event_id: IdentifierStr
    action: ActionKind
    amount_cents: NonNegativeInt = 0


type EscrowEventBatch = Annotated[tuple[EscrowEvent, ...], Field(max_length=65_536)]


class EscrowLedger(BaseModel):
    """Immutable snapshot of an escrow account satisfying principal conservation."""

    model_config = STRICT_FROZEN_CONFIG

    principal_cents: PositiveInt
    held_cents: NonNegativeInt
    released_cents: NonNegativeInt
    refunded_cents: NonNegativeInt
    state: EscrowState
    applied_event_ids: AppliedEventIds = ()

    @model_validator(mode="after")
    def _validate_ledger_invariants(self) -> Self:
        """Enforce principal conservation and closed-state zero-balance invariants."""
        total_cents = self.held_cents + self.released_cents + self.refunded_cents
        if total_cents != self.principal_cents:
            msg = (
                f"Principal conservation violated: held({self.held_cents}) + "
                f"released({self.released_cents}) + refunded({self.refunded_cents}) "
                f"!= principal({self.principal_cents})"
            )
            raise ValueError(msg)
        is_closed = self.state == EscrowState.CLOSED
        is_empty = self.held_cents == 0
        if is_closed != is_empty:
            msg = (
                f"Closed-state invariant violated: state={self.state!r} "
                f"requires held_cents == 0 iff CLOSED (held_cents={self.held_cents})"
            )
            raise ValueError(msg)
        return self

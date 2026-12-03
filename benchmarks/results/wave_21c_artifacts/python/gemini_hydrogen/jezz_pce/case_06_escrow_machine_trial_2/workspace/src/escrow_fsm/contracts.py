"""Data contracts for the escrow milestone state machine."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
)

type AppliedEventIdTuple = Annotated[tuple[IdentifierStr, ...], Field(max_length=10_000)]


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported actions on an escrow ledger."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


class EscrowEvent(BaseModel):
    """Immutable escrow transition command with an idempotency key."""

    model_config = STRICT_FROZEN_CONFIG

    event_id: IdentifierStr
    action: ActionKind
    amount_cents: NonNegativeInt = 0


class EscrowLedger(BaseModel):
    """Immutable escrow accounting ledger with principal conservation."""

    model_config = STRICT_FROZEN_CONFIG

    principal_cents: PositiveInt
    held_cents: NonNegativeInt
    released_cents: NonNegativeInt
    refunded_cents: NonNegativeInt
    state: EscrowState
    applied_event_ids: AppliedEventIdTuple = ()

    @model_validator(mode="after")
    def _validate_invariants(self) -> Self:
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Principal conservation violated: {total} != {self.principal_cents}"
            )
        is_closed = self.state == EscrowState.CLOSED
        is_empty = self.held_cents == 0
        if is_closed != is_empty:
            raise ValueError(
                f"Closed state mismatch: state={self.state}, held_cents={self.held_cents}"
            )
        return self

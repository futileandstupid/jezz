"""Domain contracts for the idempotent escrow milestone state machine."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
)

type AppliedEventIds = Annotated[tuple[IdentifierStr, ...], Field(max_length=4096)]


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Supported milestone and administrative actions on an escrow ledger."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


class EscrowEvent(BaseModel):
    """Immutable event requesting an escrow state or balance transition."""

    model_config = STRICT_FROZEN_CONFIG

    event_id: IdentifierStr
    action: ActionKind
    amount_cents: NonNegativeInt = 0


class EscrowLedger(BaseModel):
    """Immutable escrow ledger snapshot conserving principal across states."""

    model_config = STRICT_FROZEN_CONFIG

    principal_cents: PositiveInt
    held_cents: NonNegativeInt
    released_cents: NonNegativeInt
    refunded_cents: NonNegativeInt
    state: EscrowState
    applied_event_ids: AppliedEventIds = ()

    @model_validator(mode="after")
    def _validate_invariants(self) -> Self:
        """Enforce principal conservation and closed-state zero-held invariant."""
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Principal conservation violated: {total} != {self.principal_cents}"
            )
        if (self.state == EscrowState.CLOSED) != (self.held_cents == 0):
            raise ValueError(
                f"Closed-state invariant violated: state={self.state}, held_cents={self.held_cents}"
            )
        return self

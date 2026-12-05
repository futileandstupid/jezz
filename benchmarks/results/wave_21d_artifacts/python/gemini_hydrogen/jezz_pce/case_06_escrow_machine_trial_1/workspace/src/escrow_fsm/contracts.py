from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    IdentifierStr,
    NonNegativeInt,
    PositiveInt,
)

type AppliedEventIds = Annotated[
    tuple[IdentifierStr, ...],
    Field(max_length=10_000),
]


class EscrowState(StrEnum):
    """Lifecycle states of an escrow ledger."""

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
    """Immutable command event targeting an escrow ledger."""

    model_config = STRICT_FROZEN_CONFIG

    event_id: IdentifierStr
    action: ActionKind
    amount_cents: NonNegativeInt = 0


class EscrowLedger(BaseModel):
    """Immutable state snapshot of an escrow account."""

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
        total = self.held_cents + self.released_cents + self.refunded_cents
        if total != self.principal_cents:
            raise ValueError(
                f"Principal conservation violated: {total} != {self.principal_cents}"
            )
        is_closed = self.state == EscrowState.CLOSED
        is_zero_held = self.held_cents == 0
        if is_closed != is_zero_held:
            raise ValueError(
                f"State {self.state} inconsistent with held_cents={self.held_cents}"
            )
        return self

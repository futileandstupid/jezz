"""Certified Gold Reference 03: Brownfield renovation into a table-driven escrow FSM."""

from collections.abc import Callable, Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Final, Self

import icontract
from pydantic import BaseModel, Field, model_validator

from jezz.guards import (
    STRICT_FROZEN_CONFIG,
    WIRE_TUPLE_VALIDATOR,
    IdentifierStr,
    LoopBudget,
    NonNegativeInt,
    PositiveInt,
    jezz_callable,
)


class EscrowState(StrEnum):
    """Reachable lifecycle states of an escrow principal ledger."""

    FUNDED = "funded"
    FROZEN = "frozen"
    CLOSED = "closed"


class ActionKind(StrEnum):
    """Idempotent escrow command kinds."""

    RELEASE = "release"
    REFUND = "refund"
    FREEZE = "freeze"
    UNFREEZE = "unfreeze"


class EscrowEvent(BaseModel):
    """Single immutable escrow state-transition command."""

    model_config = STRICT_FROZEN_CONFIG

    event_id: IdentifierStr
    action: ActionKind
    amount_cents: NonNegativeInt = 0


class EscrowLedger(BaseModel):
    """Immutable principal-conserving escrow state snapshot."""

    model_config = STRICT_FROZEN_CONFIG

    principal_cents: PositiveInt
    held_cents: NonNegativeInt
    released_cents: NonNegativeInt
    refunded_cents: NonNegativeInt
    state: EscrowState
    applied_event_ids: Annotated[
        tuple[IdentifierStr, ...],
        WIRE_TUPLE_VALIDATOR,
        Field(max_length=4096),
    ] = ()

    @model_validator(mode="after")
    def _enforce_conservation_and_closure(self) -> Self:
        if self.held_cents + self.released_cents + self.refunded_cents != self.principal_cents:
            msg = "EscrowLedger violated principal conservation."
            raise ValueError(msg)
        if (self.state == EscrowState.CLOSED) != (self.held_cents == 0):
            msg = "EscrowLedger CLOSED state must coincide with held_cents == 0."
            raise ValueError(msg)
        return self


@icontract.require(lambda held_cents, payout_cents: payout_cents <= held_cents)
@icontract.ensure(lambda held_cents, payout_cents, result: result + payout_cents == held_cents)
@jezz_callable
def remaining_held_cents(
    held_cents: NonNegativeInt,
    payout_cents: PositiveInt,
) -> NonNegativeInt:
    """Subtract ``payout_cents`` from ``held_cents`` with exact conservation."""
    return held_cents - payout_cents


@icontract.ensure(
    lambda principal_cents, result: (
        result.held_cents == principal_cents and result.state == EscrowState.FUNDED
    )
)
@jezz_callable
def open_escrow(principal_cents: PositiveInt) -> EscrowLedger:
    """Initialize a ``FUNDED`` escrow ledger holding ``principal_cents``."""
    return EscrowLedger(
        principal_cents=principal_cents,
        held_cents=principal_cents,
        released_cents=0,
        refunded_cents=0,
        state=EscrowState.FUNDED,
    )


def _apply_freeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    if ledger.state != EscrowState.FUNDED or event.amount_cents != 0:
        msg = "FREEZE requires FUNDED state and amount_cents == 0."
        raise ValueError(msg)
    return ledger.model_copy(
        update={
            "state": EscrowState.FROZEN,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_unfreeze(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    if ledger.state != EscrowState.FROZEN or event.amount_cents != 0:
        msg = "UNFREEZE requires FROZEN state and amount_cents == 0."
        raise ValueError(msg)
    return ledger.model_copy(
        update={
            "state": EscrowState.FUNDED,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


def _apply_payout(
    ledger: EscrowLedger,
    event: EscrowEvent,
    *,
    is_release: bool,
) -> EscrowLedger:
    if ledger.state != EscrowState.FUNDED:
        msg = f"{event.action} requires FUNDED state."
        raise ValueError(msg)
    if event.amount_cents < 1 or event.amount_cents > ledger.held_cents:
        msg = f"Invalid payout amount_cents={event.amount_cents} for held={ledger.held_cents}."
        raise ValueError(msg)
    new_held = remaining_held_cents(ledger.held_cents, event.amount_cents)
    next_state = EscrowState.CLOSED if new_held == 0 else EscrowState.FUNDED
    field_key = "released_cents" if is_release else "refunded_cents"
    prev_val = ledger.released_cents if is_release else ledger.refunded_cents
    return ledger.model_copy(
        update={
            "held_cents": new_held,
            field_key: prev_val + event.amount_cents,
            "state": next_state,
            "applied_event_ids": (*ledger.applied_event_ids, event.event_id),
        }
    )


type _ActionHandler = Callable[[EscrowLedger, EscrowEvent], EscrowLedger]

_ACTION_TABLE: Final[Mapping[ActionKind, _ActionHandler]] = MappingProxyType(
    {
        ActionKind.FREEZE: _apply_freeze,
        ActionKind.UNFREEZE: _apply_unfreeze,
        ActionKind.RELEASE: lambda led, ev: _apply_payout(led, ev, is_release=True),
        ActionKind.REFUND: lambda led, ev: _apply_payout(led, ev, is_release=False),
    }
)


@icontract.ensure(
    lambda result: (
        result.held_cents + result.released_cents + result.refunded_cents == result.principal_cents
    )
)
@jezz_callable
def apply_escrow_event(ledger: EscrowLedger, event: EscrowEvent) -> EscrowLedger:
    """Apply ``event`` idempotently while enforcing state and conservation invariants."""
    if event.event_id in ledger.applied_event_ids:
        return ledger
    if ledger.state == EscrowState.CLOSED:
        msg = f"Closed escrow rejects unseen event '{event.event_id}'."
        raise ValueError(msg)
    return _ACTION_TABLE[event.action](ledger, event)


@jezz_callable
def replay_escrow_batch(
    principal_cents: PositiveInt,
    events: Annotated[tuple[EscrowEvent, ...], WIRE_TUPLE_VALIDATOR, Field(max_length=4096)],
) -> EscrowLedger:
    """Replay an ordered batch of ``EscrowEvent``s from an initial ``principal_cents``."""
    ledger = open_escrow(principal_cents)
    budget = LoopBudget(max_steps=4096)
    for event in events:
        budget.tick()
        ledger = apply_escrow_event(ledger, event)
    return ledger

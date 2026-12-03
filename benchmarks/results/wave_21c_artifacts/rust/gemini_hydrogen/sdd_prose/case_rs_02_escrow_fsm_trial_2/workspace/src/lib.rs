use std::fmt;

/// Lifecycle state of an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

/// Supported escrow ledger event actions.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

/// An idempotent event submitted to mutate an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Immutable snapshot of an escrow ledger in exact integer cents.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Explicit domain errors returned by escrow ledger operations.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    InvalidPrincipal,
    ClosedEscrow,
    InvalidAmount,
    InvalidStateTransition,
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let msg = match self {
            Self::InvalidPrincipal => "principal_cents must be strictly positive",
            Self::ClosedEscrow => "escrow is closed and rejects new events",
            Self::InvalidAmount => "event amount_cents is out of valid bounds",
            Self::InvalidStateTransition => "action is not permitted in the current escrow state",
            Self::ArithmeticOverflow => "checked integer arithmetic overflow",
        };
        f.write_str(msg)
    }
}

impl std::error::Error for EscrowError {}

/// Initializes a new `Funded` escrow ledger with a strictly positive integer-cent principal.
pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError> {
    if principal_cents <= 0 {
        return Err(EscrowError::InvalidPrincipal);
    }

    Ok(EscrowLedger {
        principal_cents,
        held_cents: principal_cents,
        released_cents: 0,
        refunded_cents: 0,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    })
}

/// Applies an `EscrowEvent` to `ledger`, returning a new `EscrowLedger` or an `EscrowError`.
pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }

    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::ClosedEscrow);
    }

    match (ledger.state, event.action) {
        (EscrowState::Funded, ActionKind::Freeze) => {
            apply_control_transition(ledger, event, EscrowState::Frozen)
        }
        (EscrowState::Frozen, ActionKind::Unfreeze) => {
            apply_control_transition(ledger, event, EscrowState::Funded)
        }
        (EscrowState::Frozen, ActionKind::Freeze) | (EscrowState::Funded, ActionKind::Unfreeze) => {
            if event.amount_cents != 0 {
                return Err(EscrowError::InvalidAmount);
            }
            Err(EscrowError::InvalidStateTransition)
        }
        (EscrowState::Funded, ActionKind::Release | ActionKind::Refund) => {
            apply_payout(ledger, event)
        }
        (EscrowState::Frozen, ActionKind::Release | ActionKind::Refund) => {
            Err(EscrowError::InvalidStateTransition)
        }
        (EscrowState::Closed, _) => Err(EscrowError::ClosedEscrow),
    }
}

fn apply_control_transition(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount);
    }

    let mut next_ids = ledger.applied_event_ids.clone();
    next_ids.push(event.event_id.clone());

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: ledger.held_cents,
        released_cents: ledger.released_cents,
        refunded_cents: ledger.refunded_cents,
        state: next_state,
        applied_event_ids: next_ids,
    })
}

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidAmount);
    }

    let new_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;

    let (new_released, new_refunded) = match event.action {
        ActionKind::Release => (
            ledger
                .released_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?,
            ledger.refunded_cents,
        ),
        ActionKind::Refund => (
            ledger.released_cents,
            ledger
                .refunded_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?,
        ),
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateTransition);
        }
    };

    let next_state = if new_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };

    let mut next_ids = ledger.applied_event_ids.clone();
    next_ids.push(event.event_id.clone());

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: new_held,
        released_cents: new_released,
        refunded_cents: new_refunded,
        state: next_state,
        applied_event_ids: next_ids,
    })
}

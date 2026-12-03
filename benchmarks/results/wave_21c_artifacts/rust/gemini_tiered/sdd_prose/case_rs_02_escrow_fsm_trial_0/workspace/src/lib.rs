use std::error::Error;
use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    InvalidPrincipal(i64),
    EscrowClosed,
    InvalidState {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidAmount {
        action: ActionKind,
        amount_cents: i64,
        held_cents: i64,
    },
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidPrincipal(amount) => {
                write!(f, "invalid escrow principal: {amount} cents (must be > 0)")
            }
            Self::EscrowClosed => {
                write!(f, "escrow is closed and cannot accept new events")
            }
            Self::InvalidState { state, action } => {
                write!(
                    f,
                    "action {action:?} is not permitted while escrow is in state {state:?}"
                )
            }
            Self::InvalidAmount {
                action,
                amount_cents,
                held_cents,
            } => {
                write!(
                    f,
                    "invalid amount {amount_cents} cents for action {action:?} with {held_cents} cents held"
                )
            }
            Self::ArithmeticOverflow => {
                write!(f, "integer arithmetic overflow while updating escrow balances")
            }
        }
    }
}

impl Error for EscrowError {}

/// Opens a new `Funded` escrow ledger with the given strictly positive integer cent principal.
pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError> {
    if principal_cents <= 0 {
        return Err(EscrowError::InvalidPrincipal(principal_cents));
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

/// Applies an escrow event purely, returning a new `EscrowLedger` or an `EscrowError`.
pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }

    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }

    match event.action {
        ActionKind::Freeze => {
            apply_state_toggle(ledger, event, EscrowState::Funded, EscrowState::Frozen)
        }
        ActionKind::Unfreeze => {
            apply_state_toggle(ledger, event, EscrowState::Frozen, EscrowState::Funded)
        }
        ActionKind::Release | ActionKind::Refund => apply_payout(ledger, event),
    }
}

fn apply_state_toggle(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    required_state: EscrowState,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount {
            action: event.action,
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }

    if ledger.state != required_state {
        return Err(EscrowError::InvalidState {
            state: ledger.state,
            action: event.action,
        });
    }

    let mut updated = ledger.clone();
    updated.state = next_state;
    updated.applied_event_ids.push(event.event_id.clone());
    Ok(updated)
}

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidState {
            state: ledger.state,
            action: event.action,
        });
    }

    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidAmount {
            action: event.action,
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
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
            return Err(EscrowError::InvalidState {
                state: ledger.state,
                action: event.action,
            });
        }
    };

    let new_state = if new_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };

    let mut applied_event_ids = ledger.applied_event_ids.clone();
    applied_event_ids.push(event.event_id.clone());

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: new_held,
        released_cents: new_released,
        refunded_cents: new_refunded,
        state: new_state,
        applied_event_ids,
    })
}

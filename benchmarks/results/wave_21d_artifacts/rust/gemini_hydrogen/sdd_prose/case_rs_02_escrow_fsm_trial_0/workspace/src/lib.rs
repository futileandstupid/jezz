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
    InvalidPrincipal,
    ClosedLedger,
    InvalidState,
    InvalidAmount,
    InsufficientHeldFunds,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            EscrowError::InvalidPrincipal => write!(f, "principal_cents must be positive"),
            EscrowError::ClosedLedger => write!(f, "cannot apply new event to a closed ledger"),
            EscrowError::InvalidState => write!(f, "invalid ledger state for requested action"),
            EscrowError::InvalidAmount => write!(f, "invalid event amount"),
            EscrowError::InsufficientHeldFunds => write!(f, "insufficient held funds for payout"),
        }
    }
}

impl Error for EscrowError {}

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

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }

    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::ClosedLedger);
    }

    match event.action {
        ActionKind::Freeze => {
            apply_control_transition(ledger, event, EscrowState::Funded, EscrowState::Frozen)
        }
        ActionKind::Unfreeze => {
            apply_control_transition(ledger, event, EscrowState::Frozen, EscrowState::Funded)
        }
        ActionKind::Release | ActionKind::Refund => apply_payout(ledger, event),
    }
}

fn apply_control_transition(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    required_state: EscrowState,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount);
    }

    if ledger.state != required_state {
        return Err(EscrowError::InvalidState);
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
        return Err(EscrowError::InvalidState);
    }

    if event.amount_cents <= 0 {
        return Err(EscrowError::InvalidAmount);
    }

    if event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientHeldFunds);
    }

    let next_held_cents = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::InvalidAmount)?;

    let mut updated = ledger.clone();
    updated.held_cents = next_held_cents;

    match event.action {
        ActionKind::Release => {
            updated.released_cents = ledger
                .released_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::InvalidAmount)?;
        }
        ActionKind::Refund => {
            updated.refunded_cents = ledger
                .refunded_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::InvalidAmount)?;
        }
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidState);
        }
    }

    updated.state = if next_held_cents == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    updated.applied_event_ids.push(event.event_id.clone());
    Ok(updated)
}

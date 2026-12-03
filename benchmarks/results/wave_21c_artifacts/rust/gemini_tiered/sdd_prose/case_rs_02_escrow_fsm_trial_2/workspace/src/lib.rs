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
    InvalidPrincipal { principal_cents: i64 },
    EscrowClosed,
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    NonZeroAdministrativeAmount { action: ActionKind, amount_cents: i64 },
    InvalidPayoutAmount { amount_cents: i64, held_cents: i64 },
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidPrincipal { principal_cents } => {
                write!(f, "invalid principal amount: {principal_cents} cents (must be positive)")
            }
            Self::EscrowClosed => write!(f, "escrow is already closed"),
            Self::InvalidStateTransition { state, action } => {
                write!(f, "invalid state transition: cannot apply {action:?} in state {state:?}")
            }
            Self::NonZeroAdministrativeAmount { action, amount_cents } => {
                write!(f, "administrative action {action:?} requires 0 cents, got {amount_cents}")
            }
            Self::InvalidPayoutAmount { amount_cents, held_cents } => {
                write!(f, "invalid payout amount: {amount_cents} cents (held: {held_cents} cents)")
            }
            Self::ArithmeticOverflow => {
                write!(f, "arithmetic overflow during escrow calculation")
            }
        }
    }
}

impl Error for EscrowError {}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError> {
    if principal_cents <= 0 {
        return Err(EscrowError::InvalidPrincipal { principal_cents });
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
        return Err(EscrowError::EscrowClosed);
    }

    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => apply_administrative_event(ledger, event),
        ActionKind::Release | ActionKind::Refund => apply_payout_event(ledger, event),
    }
}

fn apply_administrative_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroAdministrativeAmount {
            action: event.action,
            amount_cents: event.amount_cents,
        });
    }

    let next_state = match (ledger.state, event.action) {
        (EscrowState::Funded, ActionKind::Freeze) => EscrowState::Frozen,
        (EscrowState::Frozen, ActionKind::Unfreeze) => EscrowState::Funded,
        _ => {
            return Err(EscrowError::InvalidStateTransition {
                state: ledger.state,
                action: event.action,
            });
        }
    };

    let mut next_ledger = ledger.clone();
    next_ledger.state = next_state;
    next_ledger.applied_event_ids.push(event.event_id.clone());
    Ok(next_ledger)
}

fn apply_payout_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateTransition {
            state: ledger.state,
            action: event.action,
        });
    }

    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidPayoutAmount {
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
        _ => {
            return Err(EscrowError::InvalidStateTransition {
                state: ledger.state,
                action: event.action,
            });
        }
    };

    let next_state = if new_held == 0 {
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
        state: next_state,
        applied_event_ids,
    })
}

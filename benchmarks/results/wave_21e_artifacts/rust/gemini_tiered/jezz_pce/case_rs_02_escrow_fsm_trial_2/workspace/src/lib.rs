//! Escrow finite state machine data contracts and domain error types.

use std::error::Error;
use std::fmt;

const MAX_EVENT_ID_LEN: usize = 128;

/// Lifecycle state of an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

/// Action requested by an escrow event.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

/// Event applied to an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Immutable snapshot of an escrow ledger and its applied event identifiers.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Domain errors returned by escrow state machine operations.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    NonPositivePrincipal(i64),
    InvalidEventId,
    EscrowClosed,
    NonZeroControlAmount(i64),
    InvalidStateForAction {
        state: EscrowState,
        action: ActionKind,
    },
    NonPositivePayoutAmount(i64),
    InsufficientHeldFunds {
        requested_cents: i64,
        held_cents: i64,
    },
    InvalidLedgerInvariant,
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NonPositivePrincipal(amount) => {
                write!(f, "principal_cents must be positive, got {amount}")
            }
            Self::InvalidEventId => {
                write!(f, "event_id must be non-empty and within length bounds")
            }
            Self::EscrowClosed => write!(f, "escrow is closed and rejects new events"),
            Self::NonZeroControlAmount(amount) => {
                write!(f, "control action requires amount_cents == 0, got {amount}")
            }
            Self::InvalidStateForAction { state, action } => {
                write!(f, "action {action:?} is not permitted in state {state:?}")
            }
            Self::NonPositivePayoutAmount(amount) => {
                write!(f, "payout amount_cents must be positive, got {amount}")
            }
            Self::InsufficientHeldFunds {
                requested_cents,
                held_cents,
            } => write!(
                f,
                "requested {requested_cents} cents exceeds held balance of {held_cents} cents"
            ),
            Self::InvalidLedgerInvariant => {
                write!(f, "ledger violates principal conservation or state invariants")
            }
            Self::ArithmeticOverflow => {
                write!(f, "arithmetic overflow while updating escrow ledger")
            }
        }
    }
}

impl Error for EscrowError {}

/// Opens a new funded escrow ledger with the given positive principal in cents.
pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError> {
    if principal_cents <= 0 {
        return Err(EscrowError::NonPositivePrincipal(principal_cents));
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

fn validate_ledger(ledger: &EscrowLedger) -> Result<(), EscrowError> {
    if ledger.principal_cents <= 0
        || ledger.held_cents < 0
        || ledger.released_cents < 0
        || ledger.refunded_cents < 0
    {
        return Err(EscrowError::InvalidLedgerInvariant);
    }
    let total = ledger
        .held_cents
        .checked_add(ledger.released_cents)
        .and_then(|sum| sum.checked_add(ledger.refunded_cents));
    if total != Some(ledger.principal_cents) {
        return Err(EscrowError::InvalidLedgerInvariant);
    }
    let is_closed_state = ledger.state == EscrowState::Closed;
    let is_zero_held = ledger.held_cents == 0;
    if is_closed_state != is_zero_held {
        return Err(EscrowError::InvalidLedgerInvariant);
    }
    Ok(())
}

fn apply_control_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    required_state: EscrowState,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(event.amount_cents));
    }
    if ledger.state != required_state {
        return Err(EscrowError::InvalidStateForAction {
            state: ledger.state,
            action: event.action,
        });
    }
    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_payout_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    is_release: bool,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateForAction {
            state: ledger.state,
            action: event.action,
        });
    }
    if event.amount_cents <= 0 {
        return Err(EscrowError::NonPositivePayoutAmount(event.amount_cents));
    }
    if event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientHeldFunds {
            requested_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }
    let new_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let mut next = ledger.clone();
    next.held_cents = new_held;
    if is_release {
        next.released_cents = ledger
            .released_cents
            .checked_add(event.amount_cents)
            .ok_or(EscrowError::ArithmeticOverflow)?;
    } else {
        next.refunded_cents = ledger
            .refunded_cents
            .checked_add(event.amount_cents)
            .ok_or(EscrowError::ArithmeticOverflow)?;
    }
    next.state = if new_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

/// Applies an escrow event to a ledger, returning a new ledger or a domain error.
pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.event_id.is_empty() || event.event_id.len() > MAX_EVENT_ID_LEN {
        return Err(EscrowError::InvalidEventId);
    }
    validate_ledger(ledger)?;
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }
    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }
    match event.action {
        ActionKind::Freeze => {
            apply_control_action(ledger, event, EscrowState::Funded, EscrowState::Frozen)
        }
        ActionKind::Unfreeze => {
            apply_control_action(ledger, event, EscrowState::Frozen, EscrowState::Funded)
        }
        ActionKind::Release => apply_payout_action(ledger, event, true),
        ActionKind::Refund => apply_payout_action(ledger, event, false),
    }
}

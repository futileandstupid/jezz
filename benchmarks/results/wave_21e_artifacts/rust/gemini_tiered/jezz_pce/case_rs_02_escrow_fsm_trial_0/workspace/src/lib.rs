use std::error::Error;
use std::fmt;

const MAX_EVENT_ID_LEN: usize = 128;
const MAX_APPLIED_EVENTS: usize = 100_000;

/// Finite state of an escrow ledger.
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

/// Immutable event applied to an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Snapshot of an escrow ledger conserving principal across held, released, and refunded funds.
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
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    NonZeroControlAmount(i64),
    InvalidPayoutAmount {
        amount_cents: i64,
        held_cents: i64,
    },
    ArithmeticOverflow,
    LedgerInvariantViolation,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NonPositivePrincipal(amount) => {
                write!(f, "principal_cents must be positive, got {amount}")
            }
            Self::InvalidEventId => write!(f, "event_id must be non-empty and within length bounds"),
            Self::EscrowClosed => write!(f, "escrow is closed and rejects new events"),
            Self::InvalidStateTransition { state, action } => {
                write!(f, "action {action:?} is not permitted in state {state:?}")
            }
            Self::NonZeroControlAmount(amount) => {
                write!(f, "control action requires amount_cents == 0, got {amount}")
            }
            Self::InvalidPayoutAmount {
                amount_cents,
                held_cents,
            } => write!(
                f,
                "payout amount_cents {amount_cents} must be within 1..={held_cents}"
            ),
            Self::ArithmeticOverflow => write!(f, "escrow balance calculation overflowed"),
            Self::LedgerInvariantViolation => {
                write!(f, "escrow ledger violates conservation or state invariants")
            }
        }
    }
}

impl Error for EscrowError {}

fn validate_ledger(ledger: &EscrowLedger) -> Result<(), EscrowError> {
    if ledger.principal_cents <= 0
        || ledger.held_cents < 0
        || ledger.released_cents < 0
        || ledger.refunded_cents < 0
    {
        return Err(EscrowError::LedgerInvariantViolation);
    }
    if ledger.applied_event_ids.len() > MAX_APPLIED_EVENTS {
        return Err(EscrowError::LedgerInvariantViolation);
    }
    let disbursed = ledger
        .released_cents
        .checked_add(ledger.refunded_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let total = ledger
        .held_cents
        .checked_add(disbursed)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    if total != ledger.principal_cents {
        return Err(EscrowError::LedgerInvariantViolation);
    }
    if (ledger.state == EscrowState::Closed) != (ledger.held_cents == 0) {
        return Err(EscrowError::LedgerInvariantViolation);
    }
    Ok(())
}

fn validate_event_id(event_id: &str) -> Result<(), EscrowError> {
    if event_id.is_empty() || event_id.len() > MAX_EVENT_ID_LEN {
        return Err(EscrowError::InvalidEventId);
    }
    Ok(())
}

fn apply_payout(
    next: &mut EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<(), EscrowError> {
    if amount_cents <= 0 || amount_cents > next.held_cents {
        return Err(EscrowError::InvalidPayoutAmount {
            amount_cents,
            held_cents: next.held_cents,
        });
    }
    next.held_cents = next
        .held_cents
        .checked_sub(amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    match action {
        ActionKind::Release => {
            next.released_cents = next
                .released_cents
                .checked_add(amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?;
        }
        ActionKind::Refund => {
            next.refunded_cents = next
                .refunded_cents
                .checked_add(amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?;
        }
        _ => {
            return Err(EscrowError::InvalidStateTransition {
                state: next.state,
                action,
            });
        }
    }
    if next.held_cents == 0 {
        next.state = EscrowState::Closed;
    }
    Ok(())
}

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

/// Applies an escrow event to a ledger, preserving idempotency and state-machine invariants.
pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    validate_ledger(ledger)?;
    validate_event_id(&event.event_id)?;
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }
    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }
    let mut next = ledger.clone();
    match (ledger.state, event.action) {
        (EscrowState::Funded, ActionKind::Release | ActionKind::Refund) => {
            apply_payout(&mut next, event.action, event.amount_cents)?;
        }
        (EscrowState::Funded, ActionKind::Freeze) => {
            if event.amount_cents != 0 {
                return Err(EscrowError::NonZeroControlAmount(event.amount_cents));
            }
            next.state = EscrowState::Frozen;
        }
        (EscrowState::Frozen, ActionKind::Unfreeze) => {
            if event.amount_cents != 0 {
                return Err(EscrowError::NonZeroControlAmount(event.amount_cents));
            }
            next.state = EscrowState::Funded;
        }
        (state, action) => {
            return Err(EscrowError::InvalidStateTransition { state, action });
        }
    }
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

use std::error::Error;
use std::fmt;

const MAX_EVENT_ID_LEN: usize = 128;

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
    NonPositivePrincipal(i64),
    InvalidEventId,
    EscrowClosed,
    EscrowFrozen,
    InvalidStateTransition {
        current: EscrowState,
        action: ActionKind,
    },
    NonZeroControlAmount(i64),
    NonPositivePayoutAmount(i64),
    InsufficientHeldFunds {
        requested_cents: i64,
        held_cents: i64,
    },
    InvalidLedgerState,
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NonPositivePrincipal(cents) => {
                write!(f, "principal must be positive, got {cents}")
            }
            Self::InvalidEventId => {
                write!(f, "event_id must be non-empty and within length bounds")
            }
            Self::EscrowClosed => write!(f, "escrow is closed and rejects new events"),
            Self::EscrowFrozen => write!(f, "escrow is frozen and rejects payout events"),
            Self::InvalidStateTransition { current, action } => {
                write!(f, "invalid transition from {current:?} via {action:?}")
            }
            Self::NonZeroControlAmount(cents) => {
                write!(f, "control action requires zero amount, got {cents}")
            }
            Self::NonPositivePayoutAmount(cents) => {
                write!(f, "payout amount must be positive, got {cents}")
            }
            Self::InsufficientHeldFunds {
                requested_cents,
                held_cents,
            } => {
                write!(
                    f,
                    "requested payout {requested_cents} exceeds held funds {held_cents}"
                )
            }
            Self::InvalidLedgerState => {
                write!(f, "escrow ledger violates conservation or state invariants")
            }
            Self::ArithmeticOverflow => write!(f, "escrow arithmetic overflow"),
        }
    }
}

impl Error for EscrowError {}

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
    match (ledger.state, event.action) {
        (EscrowState::Funded, ActionKind::Release) => apply_payout(ledger, event, true),
        (EscrowState::Funded, ActionKind::Refund) => apply_payout(ledger, event, false),
        (EscrowState::Funded, ActionKind::Freeze) => {
            apply_control(ledger, event, EscrowState::Frozen)
        }
        (EscrowState::Frozen, ActionKind::Unfreeze) => {
            apply_control(ledger, event, EscrowState::Funded)
        }
        (EscrowState::Frozen, ActionKind::Release | ActionKind::Refund) => {
            Err(EscrowError::EscrowFrozen)
        }
        (current, action) => Err(EscrowError::InvalidStateTransition { current, action }),
    }
}

fn validate_ledger(ledger: &EscrowLedger) -> Result<(), EscrowError> {
    if ledger.principal_cents <= 0
        || ledger.held_cents < 0
        || ledger.released_cents < 0
        || ledger.refunded_cents < 0
    {
        return Err(EscrowError::InvalidLedgerState);
    }
    let total = ledger
        .released_cents
        .checked_add(ledger.refunded_cents)
        .and_then(|sum| sum.checked_add(ledger.held_cents))
        .ok_or(EscrowError::InvalidLedgerState)?;
    if total != ledger.principal_cents {
        return Err(EscrowError::InvalidLedgerState);
    }
    let closed_matches = (ledger.state == EscrowState::Closed) == (ledger.held_cents == 0);
    if !closed_matches {
        return Err(EscrowError::InvalidLedgerState);
    }
    Ok(())
}

fn apply_control(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(event.amount_cents));
    }
    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    is_release: bool,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents <= 0 {
        return Err(EscrowError::NonPositivePayoutAmount(event.amount_cents));
    }
    if event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientHeldFunds {
            requested_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }
    let next_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let mut next = ledger.clone();
    next.held_cents = next_held;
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
    next.state = if next_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

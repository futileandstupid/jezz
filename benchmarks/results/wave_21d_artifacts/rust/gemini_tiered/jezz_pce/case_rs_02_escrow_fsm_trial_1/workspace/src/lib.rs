use std::error::Error;
use std::fmt;

const MAX_EVENT_ID_BYTES: usize = 128;
const MAX_EVENT_LOG_LEN: usize = 10_000;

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
    EventLogLimitExceeded,
    EscrowClosed,
    NonZeroControlAmount(i64),
    InvalidPayoutState(EscrowState),
    InvalidPayoutAmount { amount_cents: i64, held_cents: i64 },
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    ArithmeticOverflow,
    InvariantViolation,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NonPositivePrincipal(cents) => {
                write!(f, "principal_cents must be positive, got {cents}")
            }
            Self::InvalidEventId => write!(f, "event_id must be non-empty and at most 128 bytes"),
            Self::EventLogLimitExceeded => write!(f, "applied_event_ids exceeds maximum capacity"),
            Self::EscrowClosed => write!(f, "escrow is closed and rejects new events"),
            Self::NonZeroControlAmount(cents) => {
                write!(f, "freeze/unfreeze requires amount_cents == 0, got {cents}")
            }
            Self::InvalidPayoutState(state) => {
                write!(f, "payout action rejected in state {state:?}")
            }
            Self::InvalidPayoutAmount {
                amount_cents,
                held_cents,
            } => write!(
                f,
                "payout amount_cents {amount_cents} outside 1..={held_cents}"
            ),
            Self::InvalidStateTransition { state, action } => {
                write!(f, "invalid transition for action {action:?} in state {state:?}")
            }
            Self::ArithmeticOverflow => write!(f, "arithmetic overflow in escrow calculation"),
            Self::InvariantViolation => write!(f, "escrow ledger invariant violation"),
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

fn validate_ledger_invariants(ledger: &EscrowLedger) -> Result<(), EscrowError> {
    if ledger.principal_cents <= 0 {
        return Err(EscrowError::InvariantViolation);
    }
    if ledger.held_cents < 0 || ledger.released_cents < 0 || ledger.refunded_cents < 0 {
        return Err(EscrowError::InvariantViolation);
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
        return Err(EscrowError::InvariantViolation);
    }
    if (ledger.state == EscrowState::Closed) != (ledger.held_cents == 0) {
        return Err(EscrowError::InvariantViolation);
    }
    Ok(())
}

fn apply_control_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(event.amount_cents));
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

fn apply_payout_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidPayoutState(ledger.state));
    }
    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidPayoutAmount {
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }
    let next_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let (next_released, next_refunded) = match event.action {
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
            return Err(EscrowError::InvalidStateTransition {
                state: ledger.state,
                action: event.action,
            });
        }
    };
    let next_state = if next_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    let mut next_ids = ledger.applied_event_ids.clone();
    next_ids.push(event.event_id.clone());
    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: next_held,
        released_cents: next_released,
        refunded_cents: next_refunded,
        state: next_state,
        applied_event_ids: next_ids,
    })
}

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.event_id.is_empty() || event.event_id.len() > MAX_EVENT_ID_BYTES {
        return Err(EscrowError::InvalidEventId);
    }
    if ledger.applied_event_ids.len() > MAX_EVENT_LOG_LEN {
        return Err(EscrowError::EventLogLimitExceeded);
    }
    validate_ledger_invariants(ledger)?;
    if ledger
        .applied_event_ids
        .iter()
        .any(|existing| existing == &event.event_id)
    {
        return Ok(ledger.clone());
    }
    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }
    if ledger.applied_event_ids.len() >= MAX_EVENT_LOG_LEN {
        return Err(EscrowError::EventLogLimitExceeded);
    }
    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => apply_control_action(ledger, event),
        ActionKind::Release | ActionKind::Refund => apply_payout_action(ledger, event),
    }
}

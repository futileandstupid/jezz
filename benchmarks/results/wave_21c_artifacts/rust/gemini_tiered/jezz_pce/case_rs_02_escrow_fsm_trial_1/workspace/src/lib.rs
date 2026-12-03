use std::error::Error;
use std::fmt;

pub const MAX_EVENT_ID_LEN: usize = 128;
pub const MAX_APPLIED_EVENTS: usize = 100_000;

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
    ClosedEscrow,
    NonZeroControlAmount(i64),
    InvalidStateTransition {
        current: EscrowState,
        action: ActionKind,
    },
    InvalidPayoutAmount {
        amount_cents: i64,
        held_cents: i64,
    },
    EventHistoryLimitExceeded,
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NonPositivePrincipal(amount) => {
                write!(f, "principal amount must be positive, got {amount}")
            }
            Self::InvalidEventId => write!(f, "event_id must be non-empty and within length limit"),
            Self::ClosedEscrow => write!(f, "cannot apply new event to a closed escrow"),
            Self::NonZeroControlAmount(amount) => {
                write!(f, "freeze/unfreeze amount must be zero, got {amount}")
            }
            Self::InvalidStateTransition { current, action } => {
                write!(f, "cannot apply {action:?} in state {current:?}")
            }
            Self::InvalidPayoutAmount {
                amount_cents,
                held_cents,
            } => write!(
                f,
                "payout amount {amount_cents} must be in 1..={held_cents}"
            ),
            Self::EventHistoryLimitExceeded => {
                write!(f, "applied event history exceeds maximum capacity")
            }
            Self::ArithmeticOverflow => write!(f, "arithmetic overflow in escrow accounting"),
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
    if ledger.applied_event_ids.len() > MAX_APPLIED_EVENTS {
        return Err(EscrowError::EventHistoryLimitExceeded);
    }
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }
    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::ClosedEscrow);
    }
    if ledger.applied_event_ids.len() >= MAX_APPLIED_EVENTS {
        return Err(EscrowError::EventHistoryLimitExceeded);
    }
    let mut next = match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => {
            apply_control(ledger, event.action, event.amount_cents)?
        }
        ActionKind::Release | ActionKind::Refund => {
            apply_payout(ledger, event.action, event.amount_cents)?
        }
    };
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_control(
    ledger: &EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowLedger, EscrowError> {
    if amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(amount_cents));
    }
    let (expected_state, next_state) = match action {
        ActionKind::Freeze => (EscrowState::Funded, EscrowState::Frozen),
        ActionKind::Unfreeze => (EscrowState::Frozen, EscrowState::Funded),
        ActionKind::Release | ActionKind::Refund => {
            return Err(EscrowError::InvalidStateTransition {
                current: ledger.state,
                action,
            });
        }
    };
    if ledger.state != expected_state {
        return Err(EscrowError::InvalidStateTransition {
            current: ledger.state,
            action,
        });
    }
    let mut next = ledger.clone();
    next.state = next_state;
    Ok(next)
}

fn apply_payout(
    ledger: &EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateTransition {
            current: ledger.state,
            action,
        });
    }
    if amount_cents < 1 || amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidPayoutAmount {
            amount_cents,
            held_cents: ledger.held_cents,
        });
    }
    let next_held = ledger
        .held_cents
        .checked_sub(amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let mut next = ledger.clone();
    next.held_cents = next_held;
    match action {
        ActionKind::Release => {
            next.released_cents = ledger
                .released_cents
                .checked_add(amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?;
        }
        ActionKind::Refund => {
            next.refunded_cents = ledger
                .refunded_cents
                .checked_add(amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?;
        }
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateTransition {
                current: ledger.state,
                action,
            });
        }
    }
    if next_held == 0 {
        next.state = EscrowState::Closed;
    }
    Ok(next)
}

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
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidPrincipal { principal_cents } => {
                write!(f, "invalid principal: {principal_cents} cents (must be > 0)")
            }
            Self::EscrowClosed => write!(f, "escrow is closed and cannot accept new events"),
            Self::InvalidStateTransition { state, action } => {
                write!(f, "invalid transition: cannot apply {action:?} in state {state:?}")
            }
            Self::InvalidAmount {
                action,
                amount_cents,
                held_cents,
            } => write!(
                f,
                "invalid amount {amount_cents} cents for {action:?} with {held_cents} cents held"
            ),
            Self::ArithmeticOverflow => write!(f, "checked integer arithmetic overflow"),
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

    match (ledger.state, event.action) {
        (EscrowState::Closed, _) => Err(EscrowError::EscrowClosed),
        (EscrowState::Funded, ActionKind::Freeze) => {
            apply_hold_transition(ledger, event, EscrowState::Frozen)
        }
        (EscrowState::Frozen, ActionKind::Unfreeze) => {
            apply_hold_transition(ledger, event, EscrowState::Funded)
        }
        (EscrowState::Funded, ActionKind::Release | ActionKind::Refund) => {
            apply_payout(ledger, event)
        }
        (EscrowState::Funded, ActionKind::Unfreeze)
        | (
            EscrowState::Frozen,
            ActionKind::Freeze | ActionKind::Release | ActionKind::Refund,
        ) => Err(EscrowError::InvalidStateTransition {
            state: ledger.state,
            action: event.action,
        }),
    }
}

fn append_event_id(existing: &[String], event_id: &str) -> Vec<String> {
    let mut next_ids = Vec::with_capacity(existing.len().saturating_add(1));
    next_ids.extend(existing.iter().cloned());
    next_ids.push(event_id.to_owned());
    next_ids
}

fn apply_hold_transition(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount {
            action: event.action,
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: ledger.held_cents,
        released_cents: ledger.released_cents,
        refunded_cents: ledger.refunded_cents,
        state: next_state,
        applied_event_ids: append_event_id(&ledger.applied_event_ids, &event.event_id),
    })
}

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidAmount {
            action: event.action,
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

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: next_held,
        released_cents: next_released,
        refunded_cents: next_refunded,
        state: next_state,
        applied_event_ids: append_event_id(&ledger.applied_event_ids, &event.event_id),
    })
}

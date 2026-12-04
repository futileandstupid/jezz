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
    LedgerClosed,
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidAmount(i64),
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidPrincipal(principal) => {
                write!(f, "invalid principal_cents {principal}: must be > 0")
            }
            Self::LedgerClosed => write!(f, "cannot apply new event to a closed escrow ledger"),
            Self::InvalidStateTransition { state, action } => {
                write!(f, "invalid action {action:?} in state {state:?}")
            }
            Self::InvalidAmount(amount) => write!(f, "invalid event amount_cents: {amount}"),
            Self::ArithmeticOverflow => write!(f, "integer arithmetic overflow"),
        }
    }
}

impl std::error::Error for EscrowError {}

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

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger
        .applied_event_ids
        .iter()
        .any(|id| id == &event.event_id)
    {
        return Ok(ledger.clone());
    }

    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::LedgerClosed);
    }

    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => apply_control_event(ledger, event),
        ActionKind::Release | ActionKind::Refund => apply_payout_event(ledger, event),
    }
}

fn apply_control_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount(event.amount_cents));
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

    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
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
        return Err(EscrowError::InvalidAmount(event.amount_cents));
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

    let mut next = ledger.clone();
    next.held_cents = new_held;
    next.released_cents = new_released;
    next.refunded_cents = new_refunded;
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

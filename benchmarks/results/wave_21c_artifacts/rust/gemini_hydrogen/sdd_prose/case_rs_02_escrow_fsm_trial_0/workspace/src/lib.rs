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
    ClosedState,
    FrozenState,
    InvalidStateTransition,
    InvalidAmount,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            EscrowError::InvalidPrincipal => {
                write!(f, "principal_cents must be strictly positive")
            }
            EscrowError::ClosedState => write!(f, "escrow ledger is already closed"),
            EscrowError::FrozenState => write!(f, "escrow ledger is currently frozen"),
            EscrowError::InvalidStateTransition => {
                write!(f, "invalid state transition for escrow ledger")
            }
            EscrowError::InvalidAmount => write!(f, "invalid event amount in cents"),
        }
    }
}

impl std::error::Error for EscrowError {}

/// Opens a new escrow ledger with a strictly positive principal in cents.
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

/// Applies an escrow event to a ledger, returning a new ledger without mutating the input.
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
        return Err(EscrowError::ClosedState);
    }

    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => apply_control(ledger, event),
        ActionKind::Release | ActionKind::Refund => apply_payout(ledger, event),
    }
}

fn apply_control(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount);
    }

    let next_state = match (ledger.state, event.action) {
        (EscrowState::Funded, ActionKind::Freeze) => EscrowState::Frozen,
        (EscrowState::Frozen, ActionKind::Unfreeze) => EscrowState::Funded,
        _ => return Err(EscrowError::InvalidStateTransition),
    };

    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_payout(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError> {
    if ledger.state == EscrowState::Frozen {
        return Err(EscrowError::FrozenState);
    }

    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidAmount);
    }

    let new_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::InvalidAmount)?;

    let mut next = ledger.clone();
    next.held_cents = new_held;

    match event.action {
        ActionKind::Release => {
            next.released_cents = ledger
                .released_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::InvalidAmount)?;
        }
        ActionKind::Refund => {
            next.refunded_cents = ledger
                .refunded_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::InvalidAmount)?;
        }
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateTransition);
        }
    }

    next.state = if new_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    next.applied_event_ids.push(event.event_id.clone());

    Ok(next)
}

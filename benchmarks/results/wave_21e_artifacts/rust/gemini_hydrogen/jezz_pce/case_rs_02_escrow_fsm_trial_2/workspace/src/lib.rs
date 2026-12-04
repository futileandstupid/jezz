const MAX_EVENT_ID_LEN: usize = 128;
const MAX_APPLIED_EVENTS: usize = 10_000;

/// Lifecycle state of an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

/// Supported event action kinds for escrow state transitions.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

/// Idempotent event payload targeting an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Immutable snapshot of an escrow ledger and its applied event log.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Domain errors for escrow initialization and event application.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    InvalidPrincipal(i64),
    InvalidEventId,
    EscrowClosed,
    EscrowFrozen,
    InvalidStateTransition,
    InvalidAmount(i64),
    InsufficientFunds {
        requested_cents: i64,
        available_cents: i64,
    },
    EventLogLimitExceeded,
}

/// Opens a new funded escrow ledger with a strictly positive principal.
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

fn apply_payout(
    ledger: &EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state == EscrowState::Frozen {
        return Err(EscrowError::EscrowFrozen);
    }
    if amount_cents <= 0 {
        return Err(EscrowError::InvalidAmount(amount_cents));
    }
    if amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientFunds {
            requested_cents: amount_cents,
            available_cents: ledger.held_cents,
        });
    }
    let mut next = ledger.clone();
    next.held_cents -= amount_cents;
    match action {
        ActionKind::Release => next.released_cents += amount_cents,
        ActionKind::Refund => next.refunded_cents += amount_cents,
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateTransition);
        }
    }
    if next.held_cents == 0 {
        next.state = EscrowState::Closed;
    }
    Ok(next)
}

fn apply_freeze_toggle(
    ledger: &EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowLedger, EscrowError> {
    if amount_cents != 0 {
        return Err(EscrowError::InvalidAmount(amount_cents));
    }
    let next_state = match (ledger.state, action) {
        (EscrowState::Funded, ActionKind::Freeze) => EscrowState::Frozen,
        (EscrowState::Frozen, ActionKind::Unfreeze) => EscrowState::Funded,
        _ => return Err(EscrowError::InvalidStateTransition),
    };
    let mut next = ledger.clone();
    next.state = next_state;
    Ok(next)
}

/// Applies an idempotent escrow event to a ledger snapshot, returning the next state.
pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.event_id.is_empty() || event.event_id.len() > MAX_EVENT_ID_LEN {
        return Err(EscrowError::InvalidEventId);
    }
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }
    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }
    if ledger.applied_event_ids.len() >= MAX_APPLIED_EVENTS {
        return Err(EscrowError::EventLogLimitExceeded);
    }
    let mut next = match event.action {
        ActionKind::Release | ActionKind::Refund => {
            apply_payout(ledger, event.action, event.amount_cents)?
        }
        ActionKind::Freeze | ActionKind::Unfreeze => {
            apply_freeze_toggle(ledger, event.action, event.amount_cents)?
        }
    };
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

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

/// Idempotent event applied to an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Immutable snapshot of an escrow ledger state.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Domain errors for escrow ledger operations.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    NonPositivePrincipal(i64),
    InvalidEventId,
    EscrowClosed,
    InvalidAmount(i64),
    InsufficientHeldFunds,
    InvalidStateTransition,
}

/// Opens a new funded escrow ledger with a strictly positive principal.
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

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    is_release: bool,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateTransition);
    }
    if event.amount_cents <= 0 {
        return Err(EscrowError::InvalidAmount(event.amount_cents));
    }
    if event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientHeldFunds);
    }
    let mut next = ledger.clone();
    next.held_cents -= event.amount_cents;
    if is_release {
        next.released_cents += event.amount_cents;
    } else {
        next.refunded_cents += event.amount_cents;
    }
    next.state = if next.held_cents == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_freeze_toggle(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    freeze: bool,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount(event.amount_cents));
    }
    let (expected_state, next_state) = if freeze {
        (EscrowState::Funded, EscrowState::Frozen)
    } else {
        (EscrowState::Frozen, EscrowState::Funded)
    };
    if ledger.state != expected_state {
        return Err(EscrowError::InvalidStateTransition);
    }
    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

/// Applies an idempotent escrow event to the ledger, returning the next state.
pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.event_id.is_empty() || event.event_id.len() > 128 {
        return Err(EscrowError::InvalidEventId);
    }
    if ledger.applied_event_ids.contains(&event.event_id) {
        return Ok(ledger.clone());
    }
    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }
    match event.action {
        ActionKind::Release => apply_payout(ledger, event, true),
        ActionKind::Refund => apply_payout(ledger, event, false),
        ActionKind::Freeze => apply_freeze_toggle(ledger, event, true),
        ActionKind::Unfreeze => apply_freeze_toggle(ledger, event, false),
    }
}

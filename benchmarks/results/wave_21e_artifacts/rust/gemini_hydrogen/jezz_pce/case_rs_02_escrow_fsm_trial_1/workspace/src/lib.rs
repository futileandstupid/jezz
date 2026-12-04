/// Lifecycle state of an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

/// Event action applied to an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

/// Idempotent command event targeting an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Immutable-by-transition state of an escrow account.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Domain errors returned by escrow state transitions.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    NonPositivePrincipal(i64),
    InvalidEventId,
    EscrowClosed,
    EscrowFrozen,
    EscrowNotFrozen,
    AlreadyFrozen,
    NonZeroControlAmount(i64),
    InvalidPayoutAmount(i64),
    InsufficientHeldFunds {
        requested_cents: i64,
        held_cents: i64,
    },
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

fn apply_control_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(event.amount_cents));
    }
    let next_state = match (event.action, ledger.state) {
        (ActionKind::Freeze, EscrowState::Funded) => EscrowState::Frozen,
        (ActionKind::Freeze, EscrowState::Frozen) => return Err(EscrowError::AlreadyFrozen),
        (ActionKind::Unfreeze, EscrowState::Frozen) => EscrowState::Funded,
        (ActionKind::Unfreeze, EscrowState::Funded) => return Err(EscrowError::EscrowNotFrozen),
        _ => return Err(EscrowError::EscrowClosed),
    };
    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_payout_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state == EscrowState::Frozen {
        return Err(EscrowError::EscrowFrozen);
    }
    if event.amount_cents <= 0 {
        return Err(EscrowError::InvalidPayoutAmount(event.amount_cents));
    }
    if event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientHeldFunds {
            requested_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }
    let mut next = ledger.clone();
    next.held_cents -= event.amount_cents;
    match event.action {
        ActionKind::Release => next.released_cents += event.amount_cents,
        ActionKind::Refund => next.refunded_cents += event.amount_cents,
        ActionKind::Freeze | ActionKind::Unfreeze => {}
    }
    if next.held_cents == 0 {
        next.state = EscrowState::Closed;
    }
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
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }
    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }
    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => apply_control_action(ledger, event),
        ActionKind::Release | ActionKind::Refund => apply_payout_action(ledger, event),
    }
}

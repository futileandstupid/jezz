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

/// An idempotent event applied to an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Immutable snapshot of an escrow ledger's balances and state.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Errors returned by escrow operations.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowError {
    InvalidPrincipal,
    EscrowClosed,
    InvalidAmount,
    InsufficientFunds,
    InvalidStateTransition,
    Overflow,
}

/// Opens a new escrow ledger with a strictly positive integer cent principal.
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

/// Applies an escrow event to a ledger, returning a new ledger or an error.
pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
        return Ok(ledger.clone());
    }

    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }

    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => apply_control_transition(ledger, event),
        ActionKind::Release | ActionKind::Refund => apply_payout(ledger, event),
    }
}

fn apply_control_transition(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount);
    }

    let (expected_state, target_state) = match event.action {
        ActionKind::Freeze => (EscrowState::Funded, EscrowState::Frozen),
        ActionKind::Unfreeze => (EscrowState::Frozen, EscrowState::Funded),
        ActionKind::Release | ActionKind::Refund => {
            return Err(EscrowError::InvalidStateTransition);
        }
    };

    if ledger.state != expected_state {
        return Err(EscrowError::InvalidStateTransition);
    }

    let mut next = ledger.clone();
    next.state = target_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateTransition);
    }

    if event.amount_cents <= 0 {
        return Err(EscrowError::InvalidAmount);
    }

    if event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientFunds);
    }

    let new_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::Overflow)?;

    let (new_released, new_refunded) = match event.action {
        ActionKind::Release => (
            ledger
                .released_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::Overflow)?,
            ledger.refunded_cents,
        ),
        ActionKind::Refund => (
            ledger.released_cents,
            ledger
                .refunded_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::Overflow)?,
        ),
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateTransition);
        }
    };

    let new_state = if new_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };

    let mut next = ledger.clone();
    next.held_cents = new_held;
    next.released_cents = new_released;
    next.refunded_cents = new_refunded;
    next.state = new_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

/// Lifecycle state of an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

/// Domain action requested by an escrow event.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

/// Idempotent command event applied to an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Immutable snapshot of an escrow account and its applied event log.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Domain errors returned by escrow state machine operations.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    NonPositivePrincipal(i64),
    InvalidEventId,
    EscrowClosed,
    InvalidStateForAction,
    NonZeroAmountForStateTransition(i64),
    InvalidPayoutAmount(i64),
    ArithmeticOverflow,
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

fn apply_state_transition(
    ledger: &EscrowLedger,
    event_id: &str,
    amount_cents: i64,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if amount_cents != 0 {
        return Err(EscrowError::NonZeroAmountForStateTransition(amount_cents));
    }
    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event_id.to_string());
    Ok(next)
}

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    is_release: bool,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents <= 0 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidPayoutAmount(event.amount_cents));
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

/// Applies an idempotent command event to an escrow ledger, returning the next ledger state.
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
    match (&ledger.state, &event.action) {
        (EscrowState::Funded, ActionKind::Freeze) => {
            apply_state_transition(ledger, &event.event_id, event.amount_cents, EscrowState::Frozen)
        }
        (EscrowState::Frozen, ActionKind::Unfreeze) => {
            apply_state_transition(ledger, &event.event_id, event.amount_cents, EscrowState::Funded)
        }
        (EscrowState::Funded, ActionKind::Release) => apply_payout(ledger, event, true),
        (EscrowState::Funded, ActionKind::Refund) => apply_payout(ledger, event, false),
        _ => Err(EscrowError::InvalidStateForAction),
    }
}

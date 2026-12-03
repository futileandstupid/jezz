/// Lifecycle state of an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    /// Escrow holds funds and permits releases, refunds, or freezing.
    Funded,
    /// Escrow is frozen; payouts are blocked until unfrozen.
    Frozen,
    /// Escrow is closed with zero remaining held funds.
    Closed,
}

/// Action requested by an escrow event.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    /// Release funds from held balance to released balance.
    Release,
    /// Refund funds from held balance to refunded balance.
    Refund,
    /// Freeze an active funded escrow.
    Freeze,
    /// Unfreeze a frozen escrow back to funded.
    Unfreeze,
}

/// Domain event applied to an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Immutable snapshot of an escrow finite state machine.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Typed domain errors for escrow initialization and event application.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    NonPositivePrincipal(i64),
    InvalidEventId,
    EscrowClosed,
    NonZeroFreezeAmount(i64),
    InvalidStateForAction,
    InvalidPayoutAmount(i64),
    InsufficientHeldFunds,
    ArithmeticOverflow,
}

const MAX_EVENT_ID_LEN: usize = 128;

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

fn apply_freeze_transition(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    expected_state: EscrowState,
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroFreezeAmount(event.amount_cents));
    }
    if ledger.state != expected_state {
        return Err(EscrowError::InvalidStateForAction);
    }
    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    is_release: bool,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateForAction);
    }
    if event.amount_cents <= 0 {
        return Err(EscrowError::InvalidPayoutAmount(event.amount_cents));
    }
    if event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientHeldFunds);
    }
    let new_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let mut next = ledger.clone();
    next.held_cents = new_held;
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
    if new_held == 0 {
        next.state = EscrowState::Closed;
    }
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

/// Applies an escrow event idempotently to an immutable escrow ledger snapshot.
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
    match event.action {
        ActionKind::Freeze => {
            apply_freeze_transition(ledger, event, EscrowState::Funded, EscrowState::Frozen)
        }
        ActionKind::Unfreeze => {
            apply_freeze_transition(ledger, event, EscrowState::Frozen, EscrowState::Funded)
        }
        ActionKind::Release => apply_payout(ledger, event, true),
        ActionKind::Refund => apply_payout(ledger, event, false),
    }
}

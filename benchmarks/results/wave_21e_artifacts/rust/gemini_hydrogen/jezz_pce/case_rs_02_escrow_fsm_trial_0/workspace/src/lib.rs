/// Lifecycle state of an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

/// Supported event actions on an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

/// An idempotent escrow command event.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

/// Accounting and state snapshot of an escrow instance.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

/// Domain errors returned by escrow operations.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    NonPositivePrincipal(i64),
    EmptyEventId,
    EventIdTooLong(usize),
    EscrowClosed,
    EscrowFrozen,
    EscrowNotFrozen,
    NonZeroControlAmount(i64),
    InvalidPayoutAmount(i64),
    InsufficientHeldFunds { requested: i64, available: i64 },
    ArithmeticOverflow,
}

const MAX_EVENT_ID_LEN: usize = 128;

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

fn apply_control_action(
    state: EscrowState,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowState, EscrowError> {
    if amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(amount_cents));
    }
    match (action, state) {
        (ActionKind::Freeze, EscrowState::Funded) => Ok(EscrowState::Frozen),
        (ActionKind::Freeze, EscrowState::Frozen) => Err(EscrowError::EscrowFrozen),
        (ActionKind::Unfreeze, EscrowState::Frozen) => Ok(EscrowState::Funded),
        (ActionKind::Unfreeze, EscrowState::Funded) => Err(EscrowError::EscrowNotFrozen),
        (_, EscrowState::Closed) => Err(EscrowError::EscrowClosed),
        _ => Err(EscrowError::EscrowClosed),
    }
}

fn apply_payout_action(
    ledger: &EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state == EscrowState::Frozen {
        return Err(EscrowError::EscrowFrozen);
    }
    if amount_cents <= 0 {
        return Err(EscrowError::InvalidPayoutAmount(amount_cents));
    }
    if amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientHeldFunds {
            requested: amount_cents,
            available: ledger.held_cents,
        });
    }
    let next_held = ledger
        .held_cents
        .checked_sub(amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let (next_released, next_refunded) = match action {
        ActionKind::Release => (
            ledger
                .released_cents
                .checked_add(amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?,
            ledger.refunded_cents,
        ),
        ActionKind::Refund => (
            ledger.released_cents,
            ledger
                .refunded_cents
                .checked_add(amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?,
        ),
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::NonZeroControlAmount(amount_cents));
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
        applied_event_ids: ledger.applied_event_ids.clone(),
    })
}

/// Applies an escrow event to the ledger with idempotent event-id replay.
pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.event_id.is_empty() {
        return Err(EscrowError::EmptyEventId);
    }
    if event.event_id.len() > MAX_EVENT_ID_LEN {
        return Err(EscrowError::EventIdTooLong(event.event_id.len()));
    }
    if ledger
        .applied_event_ids
        .iter()
        .any(|id| id == &event.event_id)
    {
        return Ok(ledger.clone());
    }
    if ledger.state == EscrowState::Closed {
        return Err(EscrowError::EscrowClosed);
    }
    let mut next = match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => {
            let next_state = apply_control_action(ledger.state, event.action, event.amount_cents)?;
            let mut updated = ledger.clone();
            updated.state = next_state;
            updated
        }
        ActionKind::Release | ActionKind::Refund => {
            apply_payout_action(ledger, event.action, event.amount_cents)?
        }
    };
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

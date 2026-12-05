const MAX_EVENT_ID_LEN: usize = 128;
const MAX_APPLIED_EVENTS: usize = 10_000;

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
    NonPositivePrincipal(i64),
    InvalidEventId,
    LedgerClosed,
    LedgerFrozen,
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    NonZeroControlAmount(i64),
    InvalidPayoutAmount {
        amount_cents: i64,
        held_cents: i64,
    },
    ArithmeticOverflow,
    EventLogCapacityExceeded,
}

/// Opens a new escrow ledger with a strictly positive principal in cents.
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
    next_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(event.amount_cents));
    }
    let mut next = ledger.clone();
    next.state = next_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_payout_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidPayoutAmount {
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }
    let next_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let mut next = ledger.clone();
    next.held_cents = next_held;
    match event.action {
        ActionKind::Release => {
            next.released_cents = ledger
                .released_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?;
        }
        ActionKind::Refund => {
            next.refunded_cents = ledger
                .refunded_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?;
        }
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateTransition {
                state: ledger.state,
                action: event.action,
            });
        }
    }
    next.state = if next_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

/// Applies an escrow event with idempotent replay and finite state guards.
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
        return Err(EscrowError::LedgerClosed);
    }
    if ledger.applied_event_ids.len() >= MAX_APPLIED_EVENTS {
        return Err(EscrowError::EventLogCapacityExceeded);
    }
    match (ledger.state, event.action) {
        (EscrowState::Funded, ActionKind::Release | ActionKind::Refund) => {
            apply_payout_action(ledger, event)
        }
        (EscrowState::Funded, ActionKind::Freeze) => {
            apply_control_action(ledger, event, EscrowState::Frozen)
        }
        (EscrowState::Frozen, ActionKind::Unfreeze) => {
            apply_control_action(ledger, event, EscrowState::Funded)
        }
        (EscrowState::Frozen, ActionKind::Release | ActionKind::Refund) => {
            Err(EscrowError::LedgerFrozen)
        }
        (state, action) => Err(EscrowError::InvalidStateTransition { state, action }),
    }
}

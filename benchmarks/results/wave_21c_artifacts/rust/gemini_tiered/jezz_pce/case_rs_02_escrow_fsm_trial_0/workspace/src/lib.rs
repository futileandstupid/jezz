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
    NonZeroControlAmount(i64),
    InvalidStateForAction {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidPayoutAmount {
        amount_cents: i64,
        held_cents: i64,
    },
    ArithmeticOverflow,
    TooManyAppliedEvents,
    CorruptedLedgerInvariant,
}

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

fn validate_ledger_invariant(ledger: &EscrowLedger) -> Result<(), EscrowError> {
    if ledger.principal_cents <= 0
        || ledger.held_cents < 0
        || ledger.released_cents < 0
        || ledger.refunded_cents < 0
    {
        return Err(EscrowError::CorruptedLedgerInvariant);
    }
    let sum = ledger
        .held_cents
        .checked_add(ledger.released_cents)
        .and_then(|partial| partial.checked_add(ledger.refunded_cents))
        .ok_or(EscrowError::CorruptedLedgerInvariant)?;
    if sum != ledger.principal_cents {
        return Err(EscrowError::CorruptedLedgerInvariant);
    }
    let is_closed = ledger.state == EscrowState::Closed;
    let zero_held = ledger.held_cents == 0;
    if is_closed != zero_held {
        return Err(EscrowError::CorruptedLedgerInvariant);
    }
    Ok(())
}

fn apply_control_action(
    state: EscrowState,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowState, EscrowError> {
    if amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(amount_cents));
    }
    match (state, action) {
        (EscrowState::Funded, ActionKind::Freeze) => Ok(EscrowState::Frozen),
        (EscrowState::Frozen, ActionKind::Unfreeze) => Ok(EscrowState::Funded),
        _ => Err(EscrowError::InvalidStateForAction { state, action }),
    }
}

fn apply_payout_action(
    ledger: &EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<(i64, i64, i64, EscrowState), EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateForAction {
            state: ledger.state,
            action,
        });
    }
    if amount_cents < 1 || amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidPayoutAmount {
            amount_cents,
            held_cents: ledger.held_cents,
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
        _ => {
            return Err(EscrowError::InvalidStateForAction {
                state: ledger.state,
                action,
            });
        }
    };
    let next_state = if next_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    Ok((next_held, next_released, next_refunded, next_state))
}

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.event_id.is_empty() || event.event_id.len() > MAX_EVENT_ID_LEN {
        return Err(EscrowError::InvalidEventId);
    }
    if ledger.applied_event_ids.len() > MAX_APPLIED_EVENTS {
        return Err(EscrowError::TooManyAppliedEvents);
    }
    validate_ledger_invariant(ledger)?;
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
    if ledger.applied_event_ids.len() == MAX_APPLIED_EVENTS {
        return Err(EscrowError::TooManyAppliedEvents);
    }
    let mut next = ledger.clone();
    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => {
            next.state = apply_control_action(ledger.state, event.action, event.amount_cents)?;
        }
        ActionKind::Release | ActionKind::Refund => {
            let (held, released, refunded, state) =
                apply_payout_action(ledger, event.action, event.amount_cents)?;
            next.held_cents = held;
            next.released_cents = released;
            next.refunded_cents = refunded;
            next.state = state;
        }
    }
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

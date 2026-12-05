use std::error::Error;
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
    InvalidPrincipal(i64),
    EscrowClosed,
    EscrowFrozen,
    InvalidAmount(i64),
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            EscrowError::InvalidPrincipal(cents) => {
                write!(f, "invalid escrow principal: {cents} cents (must be > 0)")
            }
            EscrowError::EscrowClosed => {
                write!(f, "escrow is closed and cannot accept new events")
            }
            EscrowError::EscrowFrozen => {
                write!(f, "escrow is frozen and cannot process payouts")
            }
            EscrowError::InvalidAmount(cents) => {
                write!(f, "invalid event amount: {cents} cents")
            }
            EscrowError::ArithmeticOverflow => {
                write!(f, "arithmetic overflow while updating escrow balances")
            }
        }
    }
}

impl Error for EscrowError {}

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
        ActionKind::Freeze => apply_control_transition(ledger, event, EscrowState::Frozen),
        ActionKind::Unfreeze => apply_control_transition(ledger, event, EscrowState::Funded),
        ActionKind::Release => apply_payout(ledger, event, true),
        ActionKind::Refund => apply_payout(ledger, event, false),
    }
}

fn apply_control_transition(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    target_state: EscrowState,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount(event.amount_cents));
    }

    let mut next = ledger.clone();
    next.state = target_state;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_payout(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
    is_release: bool,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state == EscrowState::Frozen {
        return Err(EscrowError::EscrowFrozen);
    }

    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidAmount(event.amount_cents));
    }

    let next_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;

    let (next_released, next_refunded) = if is_release {
        (
            ledger
                .released_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?,
            ledger.refunded_cents,
        )
    } else {
        (
            ledger.released_cents,
            ledger
                .refunded_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?,
        )
    };

    let next_state = if next_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };

    let mut applied_event_ids = ledger.applied_event_ids.clone();
    applied_event_ids.push(event.event_id.clone());

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: next_held,
        released_cents: next_released,
        refunded_cents: next_refunded,
        state: next_state,
        applied_event_ids,
    })
}

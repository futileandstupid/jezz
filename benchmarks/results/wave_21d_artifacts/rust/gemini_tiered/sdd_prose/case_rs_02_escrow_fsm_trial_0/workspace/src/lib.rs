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
    InvalidPrincipal { principal_cents: i64 },
    EscrowClosed,
    InvalidStateForAction { state: EscrowState, action: ActionKind },
    NonZeroAmountForStateAction { action: ActionKind, amount_cents: i64 },
    InvalidPayoutAmount { amount_cents: i64, held_cents: i64 },
    ArithmeticOverflow,
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            EscrowError::InvalidPrincipal { principal_cents } => {
                write!(
                    f,
                    "invalid escrow principal: {principal_cents} cents (must be > 0)"
                )
            }
            EscrowError::EscrowClosed => {
                write!(f, "escrow is closed and cannot accept new events")
            }
            EscrowError::InvalidStateForAction { state, action } => {
                write!(
                    f,
                    "action {action:?} is not valid while escrow is in state {state:?}"
                )
            }
            EscrowError::NonZeroAmountForStateAction {
                action,
                amount_cents,
            } => {
                write!(
                    f,
                    "state transition action {action:?} requires amount_cents == 0, got {amount_cents}"
                )
            }
            EscrowError::InvalidPayoutAmount {
                amount_cents,
                held_cents,
            } => {
                write!(
                    f,
                    "invalid payout amount {amount_cents} cents for held balance {held_cents} cents"
                )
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
        return Err(EscrowError::InvalidPrincipal { principal_cents });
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
        ActionKind::Freeze | ActionKind::Unfreeze => apply_state_action(ledger, event),
        ActionKind::Release | ActionKind::Refund => apply_payout_action(ledger, event),
    }
}

fn append_event_id(existing: &[String], event_id: &str) -> Vec<String> {
    let mut next_ids = Vec::with_capacity(existing.len().saturating_add(1));
    next_ids.extend(existing.iter().cloned());
    next_ids.push(event_id.to_owned());
    next_ids
}

fn apply_state_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroAmountForStateAction {
            action: event.action,
            amount_cents: event.amount_cents,
        });
    }

    let next_state = match (ledger.state, event.action) {
        (EscrowState::Funded, ActionKind::Freeze) => EscrowState::Frozen,
        (EscrowState::Frozen, ActionKind::Unfreeze) => EscrowState::Funded,
        _ => {
            return Err(EscrowError::InvalidStateForAction {
                state: ledger.state,
                action: event.action,
            });
        }
    };

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: ledger.held_cents,
        released_cents: ledger.released_cents,
        refunded_cents: ledger.refunded_cents,
        state: next_state,
        applied_event_ids: append_event_id(&ledger.applied_event_ids, &event.event_id),
    })
}

fn apply_payout_action(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateForAction {
            state: ledger.state,
            action: event.action,
        });
    }

    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidPayoutAmount {
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }

    let new_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;

    let (new_released, new_refunded) = match event.action {
        ActionKind::Release => {
            let released = ledger
                .released_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?;
            (released, ledger.refunded_cents)
        }
        ActionKind::Refund => {
            let refunded = ledger
                .refunded_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::ArithmeticOverflow)?;
            (ledger.released_cents, refunded)
        }
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateForAction {
                state: ledger.state,
                action: event.action,
            });
        }
    };

    let next_state = if new_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: new_held,
        released_cents: new_released,
        refunded_cents: new_refunded,
        state: next_state,
        applied_event_ids: append_event_id(&ledger.applied_event_ids, &event.event_id),
    })
}

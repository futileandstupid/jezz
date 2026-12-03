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
    InvalidPrincipal {
        principal_cents: i64,
    },
    EscrowClosed,
    EscrowFrozen,
    InvalidAmount {
        action: ActionKind,
        amount_cents: i64,
        held_cents: i64,
    },
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
}

impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            EscrowError::InvalidPrincipal { principal_cents } => {
                write!(
                    f,
                    "invalid principal: {principal_cents} cents (must be strictly positive)"
                )
            }
            EscrowError::EscrowClosed => {
                write!(f, "escrow is closed and cannot accept new events")
            }
            EscrowError::EscrowFrozen => {
                write!(f, "escrow is frozen; payouts are blocked")
            }
            EscrowError::InvalidAmount {
                action,
                amount_cents,
                held_cents,
            } => {
                write!(
                    f,
                    "invalid amount {amount_cents} cents for action {action:?} with held balance {held_cents} cents"
                )
            }
            EscrowError::InvalidStateTransition { state, action } => {
                write!(f, "invalid state transition {action:?} from state {state:?}")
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

    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => apply_control_event(ledger, event),
        ActionKind::Release | ActionKind::Refund => apply_payout_event(ledger, event),
    }
}

fn apply_control_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::InvalidAmount {
            action: event.action,
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }

    let next_state = match (ledger.state, event.action) {
        (EscrowState::Funded, ActionKind::Freeze) => EscrowState::Frozen,
        (EscrowState::Frozen, ActionKind::Unfreeze) => EscrowState::Funded,
        (EscrowState::Frozen, ActionKind::Freeze)
        | (EscrowState::Funded, ActionKind::Unfreeze) => {
            return Err(EscrowError::InvalidStateTransition {
                state: ledger.state,
                action: event.action,
            });
        }
        _ => {
            return Err(EscrowError::InvalidStateTransition {
                state: ledger.state,
                action: event.action,
            });
        }
    };

    let mut applied_event_ids = ledger.applied_event_ids.clone();
    applied_event_ids.push(event.event_id.clone());

    Ok(EscrowLedger {
        principal_cents: ledger.principal_cents,
        held_cents: ledger.held_cents,
        released_cents: ledger.released_cents,
        refunded_cents: ledger.refunded_cents,
        state: next_state,
        applied_event_ids,
    })
}

fn apply_payout_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError> {
    if ledger.state == EscrowState::Frozen {
        return Err(EscrowError::EscrowFrozen);
    }

    if event.amount_cents < 1 || event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InvalidAmount {
            action: event.action,
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }

    let next_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::InvalidAmount {
            action: event.action,
            amount_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        })?;

    let (next_released, next_refunded) = match event.action {
        ActionKind::Release => {
            let updated = ledger
                .released_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::InvalidAmount {
                    action: event.action,
                    amount_cents: event.amount_cents,
                    held_cents: ledger.held_cents,
                })?;
            (updated, ledger.refunded_cents)
        }
        ActionKind::Refund => {
            let updated = ledger
                .refunded_cents
                .checked_add(event.amount_cents)
                .ok_or(EscrowError::InvalidAmount {
                    action: event.action,
                    amount_cents: event.amount_cents,
                    held_cents: ledger.held_cents,
                })?;
            (ledger.released_cents, updated)
        }
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateTransition {
                state: ledger.state,
                action: event.action,
            });
        }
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

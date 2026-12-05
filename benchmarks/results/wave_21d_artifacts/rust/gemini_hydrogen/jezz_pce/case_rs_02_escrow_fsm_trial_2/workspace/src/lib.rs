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
    EscrowClosed,
    NonZeroControlAmount(i64),
    InvalidPayoutState(EscrowState),
    InvalidPayoutAmount {
        amount_cents: i64,
        held_cents: i64,
    },
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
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

fn apply_control_action(
    next: &mut EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<(), EscrowError> {
    if amount_cents != 0 {
        return Err(EscrowError::NonZeroControlAmount(amount_cents));
    }
    match (next.state, action) {
        (EscrowState::Funded, ActionKind::Freeze) => {
            next.state = EscrowState::Frozen;
            Ok(())
        }
        (EscrowState::Frozen, ActionKind::Unfreeze) => {
            next.state = EscrowState::Funded;
            Ok(())
        }
        _ => Err(EscrowError::InvalidStateTransition {
            state: next.state,
            action,
        }),
    }
}

fn apply_payout_action(
    next: &mut EscrowLedger,
    action: ActionKind,
    amount_cents: i64,
) -> Result<(), EscrowError> {
    if next.state != EscrowState::Funded {
        return Err(EscrowError::InvalidPayoutState(next.state));
    }
    if amount_cents < 1 || amount_cents > next.held_cents {
        return Err(EscrowError::InvalidPayoutAmount {
            amount_cents,
            held_cents: next.held_cents,
        });
    }
    next.held_cents -= amount_cents;
    match action {
        ActionKind::Release => next.released_cents += amount_cents,
        ActionKind::Refund => next.refunded_cents += amount_cents,
        ActionKind::Freeze | ActionKind::Unfreeze => {
            return Err(EscrowError::InvalidStateTransition {
                state: next.state,
                action,
            });
        }
    }
    if next.held_cents == 0 {
        next.state = EscrowState::Closed;
    }
    Ok(())
}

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
    let mut next = ledger.clone();
    match event.action {
        ActionKind::Freeze | ActionKind::Unfreeze => {
            apply_control_action(&mut next, event.action, event.amount_cents)?;
        }
        ActionKind::Release | ActionKind::Refund => {
            apply_payout_action(&mut next, event.action, event.amount_cents)?;
        }
    }
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

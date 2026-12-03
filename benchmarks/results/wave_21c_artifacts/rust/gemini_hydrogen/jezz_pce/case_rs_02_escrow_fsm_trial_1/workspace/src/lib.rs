//! Escrow finite state machine domain types and error contracts.

/// Lifecycle state of an escrow ledger.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    /// Funds are actively held and available for release, refund, or freeze.
    Funded,
    /// Payouts are suspended until unfrozen.
    Frozen,
    /// All held funds have been disbursed; no further transitions are permitted.
    Closed,
}

/// Action requested by an escrow event.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ActionKind {
    /// Disburse held funds to the beneficiary.
    Release,
    /// Return held funds to the depositor.
    Refund,
    /// Suspend payouts on a funded escrow.
    Freeze,
    /// Resume payouts on a frozen escrow.
    Unfreeze,
}

/// Idempotent command event applied to an escrow ledger.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    /// Unique idempotency key for the event.
    pub event_id: String,
    /// Transition action to perform.
    pub action: ActionKind,
    /// Amount in minor currency units (cents); must be 0 for Freeze/Unfreeze.
    pub amount_cents: i64,
}

/// Immutable-style state snapshot of an escrow account.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    /// Initial funded principal in cents.
    pub principal_cents: i64,
    /// Remaining held balance in cents.
    pub held_cents: i64,
    /// Cumulative released balance in cents.
    pub released_cents: i64,
    /// Cumulative refunded balance in cents.
    pub refunded_cents: i64,
    /// Current finite state of the escrow.
    pub state: EscrowState,
    /// Ordered log of applied event IDs for idempotent replay detection.
    pub applied_event_ids: Vec<String>,
}

/// Typed domain errors for escrow initialization and state transitions.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    /// Principal amount must be strictly positive.
    InvalidPrincipal(i64),
    /// Event identifier must be non-empty and within length bounds.
    InvalidEventId,
    /// Payout amount must be strictly positive.
    InvalidAmount(i64),
    /// Freeze and Unfreeze events require a zero amount.
    NonZeroFreezeAmount(i64),
    /// Requested payout exceeds the currently held balance.
    InsufficientHeldFunds {
        requested_cents: i64,
        held_cents: i64,
    },
    /// Escrow is closed and rejects new events.
    EscrowClosed,
    /// Escrow is frozen and rejects payouts.
    EscrowFrozen,
    /// Action is invalid in the current escrow state.
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    /// Checked integer arithmetic overflowed.
    ArithmeticOverflow,
}

/// Opens a new funded escrow ledger with the given strictly positive principal.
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

fn apply_freeze(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroFreezeAmount(event.amount_cents));
    }
    if ledger.state != EscrowState::Funded {
        return Err(EscrowError::InvalidStateTransition {
            state: ledger.state,
            action: event.action,
        });
    }
    let mut next = ledger.clone();
    next.state = EscrowState::Frozen;
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

fn apply_unfreeze(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError> {
    if event.amount_cents != 0 {
        return Err(EscrowError::NonZeroFreezeAmount(event.amount_cents));
    }
    if ledger.state != EscrowState::Frozen {
        return Err(EscrowError::InvalidStateTransition {
            state: ledger.state,
            action: event.action,
        });
    }
    let mut next = ledger.clone();
    next.state = EscrowState::Funded;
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
    if event.amount_cents <= 0 {
        return Err(EscrowError::InvalidAmount(event.amount_cents));
    }
    if event.amount_cents > ledger.held_cents {
        return Err(EscrowError::InsufficientHeldFunds {
            requested_cents: event.amount_cents,
            held_cents: ledger.held_cents,
        });
    }
    let new_held = ledger
        .held_cents
        .checked_sub(event.amount_cents)
        .ok_or(EscrowError::ArithmeticOverflow)?;
    let (new_released, new_refunded) = if is_release {
        let rel = ledger
            .released_cents
            .checked_add(event.amount_cents)
            .ok_or(EscrowError::ArithmeticOverflow)?;
        (rel, ledger.refunded_cents)
    } else {
        let ref_cents = ledger
            .refunded_cents
            .checked_add(event.amount_cents)
            .ok_or(EscrowError::ArithmeticOverflow)?;
        (ledger.released_cents, ref_cents)
    };
    let mut next = ledger.clone();
    next.held_cents = new_held;
    next.released_cents = new_released;
    next.refunded_cents = new_refunded;
    next.state = if new_held == 0 {
        EscrowState::Closed
    } else {
        EscrowState::Funded
    };
    next.applied_event_ids.push(event.event_id.clone());
    Ok(next)
}

/// Applies an idempotent command event to an escrow ledger, returning the next state.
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
    match event.action {
        ActionKind::Freeze => apply_freeze(ledger, event),
        ActionKind::Unfreeze => apply_unfreeze(ledger, event),
        ActionKind::Release => apply_payout(ledger, event, true),
        ActionKind::Refund => apply_payout(ledger, event, false),
    }
}

use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn assert_conserves_principal(ledger: &EscrowLedger) {
    let total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents;
    assert_eq!(total, ledger.principal_cents);
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn apply_and_check(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowLedger, EscrowError> {
    let next = apply_escrow_event(ledger, &make_event(event_id, action, amount_cents))?;
    assert_conserves_principal(&next);
    Ok(next)
}

#[test]
fn test_escrow_conserves_principal() -> Result<(), EscrowError> {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-100).is_err());

    let l0 = open_escrow(1_000)?;
    assert_conserves_principal(&l0);
    assert_eq!(l0.state, EscrowState::Funded);

    let l1 = apply_and_check(&l0, "e1", ActionKind::Release, 300)?;
    assert_eq!(l1.released_cents, 300);

    let l2 = apply_and_check(&l1, "e2", ActionKind::Freeze, 0)?;
    assert_eq!(l2.state, EscrowState::Frozen);

    let l3 = apply_and_check(&l2, "e3", ActionKind::Unfreeze, 0)?;
    assert_eq!(l3.state, EscrowState::Funded);

    let l4 = apply_and_check(&l3, "e4", ActionKind::Refund, 200)?;
    assert_eq!(l4.refunded_cents, 200);

    assert!(apply_escrow_event(&l4, &make_event("bad1", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("bad2", ActionKind::Refund, 600)).is_err());

    let l5 = apply_and_check(&l4, "e5", ActionKind::Release, 500)?;
    assert_eq!(l5.state, EscrowState::Closed);
    assert_eq!(l5.held_cents, 0);
    Ok(())
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() -> Result<(), EscrowError> {
    let l0 = open_escrow(1_000)?;
    let e1 = make_event("evt-1", ActionKind::Release, 400);
    let l1 = apply_escrow_event(&l0, &e1)?;
    assert_eq!(apply_escrow_event(&l1, &e1), Ok(l1.clone()));

    let l2 = apply_and_check(&l1, "evt-2", ActionKind::Freeze, 0)?;
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_eq!(apply_escrow_event(&l2, &e1), Ok(l2.clone()));

    assert!(apply_escrow_event(&l2, &make_event("evt-3", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-4", ActionKind::Refund, 100)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-bad", ActionKind::Freeze, 10)).is_err());

    let l3 = apply_and_check(&l2, "evt-5", ActionKind::Unfreeze, 0)?;
    let l4 = apply_and_check(&l3, "evt-6", ActionKind::Release, 600)?;
    assert_eq!(l4.state, EscrowState::Closed);
    assert_eq!(apply_escrow_event(&l4, &e1), Ok(l4.clone()));
    assert!(apply_escrow_event(&l4, &make_event("evt-7", ActionKind::Freeze, 0)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-8", ActionKind::Refund, 1)).is_err());
    Ok(())
}

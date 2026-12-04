use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn assert_conserves(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

fn apply_and_check(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
) -> Option<EscrowLedger> {
    let ev = make_event(event_id, action, amount_cents);
    let Ok(next) = apply_escrow_event(ledger, &ev) else {
        assert!(false, "expected apply_escrow_event to succeed");
        return None;
    };
    assert_conserves(&next);
    Some(next)
}

#[test]
fn test_escrow_conserves_principal() {
    assert_eq!(open_escrow(0), Err(EscrowError::NonPositivePrincipal(0)));
    assert_eq!(open_escrow(-50), Err(EscrowError::NonPositivePrincipal(-50)));

    let Ok(l0) = open_escrow(1000) else {
        assert!(false, "open_escrow(1000) should succeed");
        return;
    };
    assert_conserves(&l0);
    assert_eq!(l0.state, EscrowState::Funded);

    let Some(l1) = apply_and_check(&l0, "e1", ActionKind::Release, 400) else {
        return;
    };
    assert_eq!((l1.held_cents, l1.released_cents), (600, 400));

    let Some(l2) = apply_and_check(&l1, "e2", ActionKind::Freeze, 0) else {
        return;
    };
    assert_eq!(l2.state, EscrowState::Frozen);

    let Some(l3) = apply_and_check(&l2, "e3", ActionKind::Unfreeze, 0) else {
        return;
    };
    assert_eq!(l3.state, EscrowState::Funded);

    let Some(l4) = apply_and_check(&l3, "e4", ActionKind::Refund, 600) else {
        return;
    };
    assert_eq!((l4.state, l4.refunded_cents), (EscrowState::Closed, 600));
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let Ok(l0) = open_escrow(500) else {
        assert!(false, "open_escrow(500) should succeed");
        return;
    };
    let ev1 = make_event("ev-1", ActionKind::Release, 200);
    let Some(l1) = apply_and_check(&l0, "ev-1", ActionKind::Release, 200) else {
        return;
    };
    assert_eq!(apply_escrow_event(&l1, &ev1), Ok(l1.clone()));

    let Some(l2) = apply_and_check(&l1, "ev-2", ActionKind::Freeze, 0) else {
        return;
    };
    assert_eq!(apply_escrow_event(&l2, &ev1), Ok(l2.clone()));

    let ev3 = make_event("ev-3", ActionKind::Release, 100);
    let ev4 = make_event("ev-4", ActionKind::Refund, 100);
    assert_eq!(apply_escrow_event(&l2, &ev3), Err(EscrowError::EscrowFrozen));
    assert_eq!(apply_escrow_event(&l2, &ev4), Err(EscrowError::EscrowFrozen));

    let Some(l3) = apply_and_check(&l2, "ev-5", ActionKind::Unfreeze, 0) else {
        return;
    };
    let Some(l4) = apply_and_check(&l3, "ev-6", ActionKind::Refund, 300) else {
        return;
    };
    assert_eq!(l4.state, EscrowState::Closed);
    assert_eq!(apply_escrow_event(&l4, &make_event("ev-6", ActionKind::Refund, 300)), Ok(l4.clone()));
    assert_eq!(apply_escrow_event(&l4, &ev3), Err(EscrowError::EscrowClosed));
    assert_eq!(apply_escrow_event(&l4, &make_event("ev-7", ActionKind::Freeze, 0)), Err(EscrowError::EscrowClosed));
}

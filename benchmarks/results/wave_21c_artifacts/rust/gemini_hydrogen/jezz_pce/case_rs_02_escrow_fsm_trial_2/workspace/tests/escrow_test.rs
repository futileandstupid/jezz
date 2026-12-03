use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowEvent, EscrowLedger, EscrowState,
};

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn assert_conserves(ledger: &EscrowLedger, expected_principal: i64) {
    assert_eq!(ledger.principal_cents, expected_principal);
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
    expected_state: EscrowState,
) -> Option<EscrowLedger> {
    let res = apply_escrow_event(ledger, &make_event(event_id, action, amount_cents));
    let Ok(next) = res else {
        assert!(false, "expected event {event_id} to succeed");
        return None;
    };
    assert_conserves(&next, ledger.principal_cents);
    assert_eq!(next.state, expected_state);
    Some(next)
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-500).is_err());

    let Ok(l0) = open_escrow(10_000) else {
        assert!(false, "open_escrow(10_000) should succeed");
        return;
    };
    assert_conserves(&l0, 10_000);
    assert_eq!(l0.state, EscrowState::Funded);

    assert!(apply_escrow_event(&l0, &make_event("bad-zero", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&l0, &make_event("bad-over", ActionKind::Release, 10_001)).is_err());
    assert!(apply_escrow_event(&l0, &make_event("bad-freeze", ActionKind::Freeze, 100)).is_err());

    let Some(l1) = apply_and_check(&l0, "ev-1", ActionKind::Release, 3_500, EscrowState::Funded) else { return; };
    assert_eq!(l1.released_cents, 3_500);
    assert_eq!(l1.held_cents, 6_500);

    let Some(l2) = apply_and_check(&l1, "ev-2", ActionKind::Freeze, 0, EscrowState::Frozen) else { return; };
    let Some(l3) = apply_and_check(&l2, "ev-3", ActionKind::Unfreeze, 0, EscrowState::Funded) else { return; };
    let Some(l4) = apply_and_check(&l3, "ev-4", ActionKind::Refund, 2_500, EscrowState::Funded) else { return; };
    assert_eq!(l4.refunded_cents, 2_500);
    assert_eq!(l4.held_cents, 4_000);

    let Some(l5) = apply_and_check(&l4, "ev-5", ActionKind::Release, 4_000, EscrowState::Closed) else { return; };
    assert_eq!(l5.held_cents, 0);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let Ok(l0) = open_escrow(5_000) else {
        assert!(false, "open_escrow(5_000) should succeed");
        return;
    };
    let ev1 = make_event("ev-1", ActionKind::Release, 1_000);
    let Some(l1) = apply_and_check(&l0, "ev-1", ActionKind::Release, 1_000, EscrowState::Funded) else { return; };
    assert_eq!(apply_escrow_event(&l1, &ev1), Ok(l1.clone()));

    let ev2 = make_event("ev-2", ActionKind::Freeze, 0);
    let Some(l2) = apply_and_check(&l1, "ev-2", ActionKind::Freeze, 0, EscrowState::Frozen) else { return; };
    assert!(apply_escrow_event(&l2, &make_event("ev-3", ActionKind::Release, 1_000)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("ev-4", ActionKind::Refund, 1_000)).is_err());
    assert_eq!(apply_escrow_event(&l2, &ev1), Ok(l2.clone()));
    assert_eq!(apply_escrow_event(&l2, &ev2), Ok(l2.clone()));

    let Some(l3) = apply_and_check(&l2, "ev-5", ActionKind::Unfreeze, 0, EscrowState::Funded) else { return; };
    let Some(l4) = apply_and_check(&l3, "ev-6", ActionKind::Refund, 4_000, EscrowState::Closed) else { return; };
    assert_eq!(apply_escrow_event(&l4, &ev1), Ok(l4.clone()));
    assert!(apply_escrow_event(&l4, &make_event("ev-7", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("ev-8", ActionKind::Refund, 100)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("ev-9", ActionKind::Freeze, 0)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("ev-10", ActionKind::Unfreeze, 0)).is_err());
}

use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowEvent, EscrowLedger, EscrowState,
};

fn assert_conserves_principal(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(
        ledger.state == EscrowState::Closed,
        ledger.held_cents == 0
    );
}

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn step_and_check(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
    expected_state: EscrowState,
) -> Option<EscrowLedger> {
    let event = make_event(event_id, action, amount_cents);
    let Ok(next) = apply_escrow_event(ledger, &event) else {
        assert!(false, "expected event {event_id} to succeed");
        return None;
    };
    assert_conserves_principal(&next);
    assert_eq!(next.state, expected_state);
    Some(next)
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-50).is_err());

    let Ok(l0) = open_escrow(10_000) else {
        assert!(false, "open_escrow(10_000) should succeed");
        return;
    };
    assert_conserves_principal(&l0);
    assert_eq!(l0.state, EscrowState::Funded);

    let Some(l1) = step_and_check(&l0, "e1", ActionKind::Release, 4_000, EscrowState::Funded) else {
        return;
    };
    let Some(l2) = step_and_check(&l1, "e2", ActionKind::Freeze, 0, EscrowState::Frozen) else {
        return;
    };
    let Some(l3) = step_and_check(&l2, "e3", ActionKind::Unfreeze, 0, EscrowState::Funded) else {
        return;
    };
    let Some(l4) = step_and_check(&l3, "e4", ActionKind::Refund, 2_500, EscrowState::Funded) else {
        return;
    };
    assert!(apply_escrow_event(&l4, &make_event("e5", ActionKind::Release, 3_501)).is_err());

    let Some(l5) = step_and_check(&l4, "e6", ActionKind::Release, 3_500, EscrowState::Closed) else {
        return;
    };
    assert_eq!(l5.held_cents, 0);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let Ok(l0) = open_escrow(5_000) else {
        assert!(false, "open_escrow(5_000) should succeed");
        return;
    };
    let e1 = make_event("evt-1", ActionKind::Release, 2_000);
    let Some(l1) = step_and_check(&l0, "evt-1", ActionKind::Release, 2_000, EscrowState::Funded) else {
        return;
    };
    assert_eq!(apply_escrow_event(&l1, &e1), Ok(l1.clone()));

    let e2 = make_event("evt-2", ActionKind::Freeze, 0);
    let Some(l2) = step_and_check(&l1, "evt-2", ActionKind::Freeze, 0, EscrowState::Frozen) else {
        return;
    };
    assert_eq!(apply_escrow_event(&l2, &e1), Ok(l2.clone()));
    assert_eq!(apply_escrow_event(&l2, &e2), Ok(l2.clone()));

    assert!(apply_escrow_event(&l2, &make_event("evt-3", ActionKind::Release, 1_000)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-4", ActionKind::Refund, 1_000)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-bad-ctrl", ActionKind::Unfreeze, 1)).is_err());

    let Some(l3) = step_and_check(&l2, "evt-5", ActionKind::Unfreeze, 0, EscrowState::Funded) else {
        return;
    };
    let e6 = make_event("evt-6", ActionKind::Refund, 3_000);
    let Some(l4) = step_and_check(&l3, "evt-6", ActionKind::Refund, 3_000, EscrowState::Closed) else {
        return;
    };
    assert_eq!(apply_escrow_event(&l4, &e6), Ok(l4.clone()));
    assert!(apply_escrow_event(&l4, &make_event("evt-7", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-8", ActionKind::Freeze, 0)).is_err());
}

use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowEvent, EscrowLedger, EscrowState,
};

fn mk_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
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

fn verify_refund_and_close(l3: &EscrowLedger) {
    let Ok(l4) = apply_escrow_event(l3, &mk_event("e4", ActionKind::Refund, 250)) else {
        assert!(false, "expected partial refund to succeed");
        return;
    };
    assert_conserves(&l4);
    assert!(apply_escrow_event(&l4, &mk_event("e_over", ActionKind::Release, 500)).is_err());
    assert!(apply_escrow_event(&l4, &mk_event("e_zero", ActionKind::Release, 0)).is_err());

    let Ok(l5) = apply_escrow_event(&l4, &mk_event("e5", ActionKind::Release, 350)) else {
        assert!(false, "expected final release to close escrow");
        return;
    };
    assert_conserves(&l5);
    assert_eq!(l5.state, EscrowState::Closed);
}

fn verify_release_freeze_refund_close() {
    let Ok(l0) = open_escrow(1000) else {
        assert!(false, "expected open_escrow(1000) to succeed");
        return;
    };
    assert_conserves(&l0);
    assert_eq!(l0.state, EscrowState::Funded);

    let Ok(l1) = apply_escrow_event(&l0, &mk_event("e1", ActionKind::Release, 400)) else {
        assert!(false, "expected partial release to succeed");
        return;
    };
    assert_conserves(&l1);
    assert_eq!(l1.released_cents, 400);

    let Ok(l2) = apply_escrow_event(&l1, &mk_event("e2", ActionKind::Freeze, 0)) else {
        assert!(false, "expected freeze to succeed");
        return;
    };
    assert_conserves(&l2);
    assert_eq!(l2.state, EscrowState::Frozen);

    let Ok(l3) = apply_escrow_event(&l2, &mk_event("e3", ActionKind::Unfreeze, 0)) else {
        assert!(false, "expected unfreeze to succeed");
        return;
    };
    assert_conserves(&l3);
    verify_refund_and_close(&l3);
}

fn verify_full_refund_close() {
    let Ok(r0) = open_escrow(500) else {
        assert!(false, "expected open_escrow(500) to succeed");
        return;
    };
    let Ok(r1) = apply_escrow_event(&r0, &mk_event("r1", ActionKind::Refund, 500)) else {
        assert!(false, "expected full refund to close escrow");
        return;
    };
    assert_conserves(&r1);
    assert_eq!(r1.state, EscrowState::Closed);
    assert_eq!(r1.refunded_cents, 500);
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-50).is_err());
    verify_release_freeze_refund_close();
    verify_full_refund_close();
}

fn verify_frozen_and_closed_guards(l1: &EscrowLedger, e1: &EscrowEvent) {
    let e2 = mk_event("evt-2", ActionKind::Freeze, 0);
    let Ok(l2) = apply_escrow_event(l1, &e2) else {
        assert!(false, "expected evt-2 freeze to succeed");
        return;
    };
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_eq!(apply_escrow_event(&l2, e1), Ok(l2.clone()));
    assert_eq!(apply_escrow_event(&l2, &e2), Ok(l2.clone()));

    assert!(apply_escrow_event(&l2, &mk_event("evt-3", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&l2, &mk_event("evt-4", ActionKind::Refund, 100)).is_err());
    assert!(apply_escrow_event(&l2, &mk_event("evt-5", ActionKind::Unfreeze, 10)).is_err());

    let Ok(l3) = apply_escrow_event(&l2, &mk_event("evt-6", ActionKind::Unfreeze, 0)) else {
        assert!(false, "expected evt-6 unfreeze to succeed");
        return;
    };
    let e7 = mk_event("evt-7", ActionKind::Refund, 700);
    let Ok(l4) = apply_escrow_event(&l3, &e7) else {
        assert!(false, "expected evt-7 refund to close escrow");
        return;
    };
    assert_eq!(l4.state, EscrowState::Closed);
    assert_eq!(apply_escrow_event(&l4, e1), Ok(l4.clone()));
    assert_eq!(apply_escrow_event(&l4, &e7), Ok(l4.clone()));

    assert!(apply_escrow_event(&l4, &mk_event("evt-8", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&l4, &mk_event("evt-9", ActionKind::Refund, 1)).is_err());
    assert!(apply_escrow_event(&l4, &mk_event("evt-10", ActionKind::Freeze, 0)).is_err());
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let Ok(l0) = open_escrow(1000) else {
        assert!(false, "expected open_escrow(1000) to succeed");
        return;
    };
    let e1 = mk_event("evt-1", ActionKind::Release, 300);
    let Ok(l1) = apply_escrow_event(&l0, &e1) else {
        assert!(false, "expected evt-1 release to succeed");
        return;
    };
    assert_eq!(apply_escrow_event(&l1, &e1), Ok(l1.clone()));
    verify_frozen_and_closed_guards(&l1, &e1);
}

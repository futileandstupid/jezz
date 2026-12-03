use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowEvent, EscrowLedger, EscrowState,
};

fn assert_conservation(ledger: &EscrowLedger) {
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

fn apply_ok(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
) -> EscrowLedger {
    let event = make_event(event_id, action, amount_cents);
    match apply_escrow_event(ledger, &event) {
        Ok(next) => next,
        Err(err) => {
            assert!(false, "unexpected error for {event_id}: {err:?}");
            ledger.clone()
        }
    }
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-500).is_err());

    let Ok(l0) = open_escrow(1000) else {
        assert!(false, "open_escrow(1000) failed");
        return;
    };
    assert_eq!(l0.state, EscrowState::Funded);
    assert_conservation(&l0);

    let l1 = apply_ok(&l0, "e1", ActionKind::Release, 400);
    assert_eq!(l1.held_cents, 600);
    assert_eq!(l1.released_cents, 400);
    assert_conservation(&l1);

    assert!(apply_escrow_event(&l1, &make_event("bad-freeze", ActionKind::Freeze, 10)).is_err());
    assert!(apply_escrow_event(&l1, &make_event("bad-zero", ActionKind::Refund, 0)).is_err());
    assert!(apply_escrow_event(&l1, &make_event("bad-over", ActionKind::Release, 601)).is_err());

    let l2 = apply_ok(&l1, "e2", ActionKind::Freeze, 0);
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_conservation(&l2);

    let l3 = apply_ok(&l2, "e3", ActionKind::Unfreeze, 0);
    assert_eq!(l3.state, EscrowState::Funded);
    assert_conservation(&l3);

    let l4 = apply_ok(&l3, "e4", ActionKind::Refund, 250);
    assert_eq!(l4.held_cents, 350);
    assert_eq!(l4.refunded_cents, 250);
    assert_conservation(&l4);

    let l5 = apply_ok(&l4, "e5", ActionKind::Release, 350);
    assert_eq!(l5.state, EscrowState::Closed);
    assert_eq!(l5.held_cents, 0);
    assert_conservation(&l5);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let Ok(l0) = open_escrow(500) else {
        assert!(false, "open_escrow(500) failed");
        return;
    };

    let evt_release = make_event("evt-1", ActionKind::Release, 200);
    let l1 = apply_ok(&l0, "evt-1", ActionKind::Release, 200);
    assert_eq!(apply_escrow_event(&l1, &evt_release), Ok(l1.clone()));

    let evt_freeze = make_event("evt-2", ActionKind::Freeze, 0);
    let l2 = apply_ok(&l1, "evt-2", ActionKind::Freeze, 0);
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_eq!(apply_escrow_event(&l2, &evt_freeze), Ok(l2.clone()));
    assert_eq!(apply_escrow_event(&l2, &evt_release), Ok(l2.clone()));

    assert!(apply_escrow_event(&l2, &make_event("evt-3", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-4", ActionKind::Refund, 100)).is_err());

    let l3 = apply_ok(&l2, "evt-5", ActionKind::Unfreeze, 0);
    let evt_close = make_event("evt-6", ActionKind::Refund, 300);
    let l4 = apply_ok(&l3, "evt-6", ActionKind::Refund, 300);
    assert_eq!(l4.state, EscrowState::Closed);

    assert_eq!(apply_escrow_event(&l4, &evt_release), Ok(l4.clone()));
    assert_eq!(apply_escrow_event(&l4, &evt_close), Ok(l4.clone()));
    assert!(apply_escrow_event(&l4, &make_event("evt-7", ActionKind::Freeze, 0)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-8", ActionKind::Release, 1)).is_err());
}

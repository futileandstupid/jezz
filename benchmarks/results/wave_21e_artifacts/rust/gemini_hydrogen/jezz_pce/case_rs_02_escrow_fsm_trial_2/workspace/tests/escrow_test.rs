use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowError, EscrowEvent, EscrowLedger,
    EscrowState,
};

fn assert_conserves_principal(ledger: &EscrowLedger) {
    let total = ledger.held_cents + ledger.released_cents + ledger.refunded_cents;
    assert_eq!(total, ledger.principal_cents);
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

fn expect_ok(res: Result<EscrowLedger, EscrowError>) -> Option<EscrowLedger> {
    match res {
        Ok(ledger) => Some(ledger),
        Err(err) => {
            assert!(false, "expected Ok(EscrowLedger), got Err({:?})", err);
            None
        }
    }
}

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-100).is_err());

    let Some(l0) = expect_ok(open_escrow(1000)) else { return };
    assert_eq!(l0.state, EscrowState::Funded);
    assert_eq!(l0.held_cents, 1000);
    assert_conserves_principal(&l0);

    let Some(l1) = expect_ok(apply_escrow_event(&l0, &make_event("ev-1", ActionKind::Release, 400))) else { return };
    assert_eq!(l1.held_cents, 600);
    assert_eq!(l1.released_cents, 400);
    assert_conserves_principal(&l1);

    let Some(l2) = expect_ok(apply_escrow_event(&l1, &make_event("ev-2", ActionKind::Refund, 250))) else { return };
    assert_eq!(l2.held_cents, 350);
    assert_eq!(l2.refunded_cents, 250);
    assert_conserves_principal(&l2);

    assert!(apply_escrow_event(&l2, &make_event("ev-zero", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("ev-over", ActionKind::Release, 500)).is_err());

    let Some(l3) = expect_ok(apply_escrow_event(&l2, &make_event("ev-3", ActionKind::Release, 350))) else { return };
    assert_eq!(l3.state, EscrowState::Closed);
    assert_eq!(l3.held_cents, 0);
    assert_eq!(l3.released_cents, 750);
    assert_conserves_principal(&l3);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let Some(l0) = expect_ok(open_escrow(1000)) else { return };
    let ev_rel = make_event("ev-rel-1", ActionKind::Release, 300);
    let Some(l1) = expect_ok(apply_escrow_event(&l0, &ev_rel)) else { return };
    assert_eq!(expect_ok(apply_escrow_event(&l1, &ev_rel)), Some(l1.clone()));

    assert!(apply_escrow_event(&l1, &make_event("ev-frz-bad", ActionKind::Freeze, 10)).is_err());
    let ev_frz = make_event("ev-frz", ActionKind::Freeze, 0);
    let Some(l2) = expect_ok(apply_escrow_event(&l1, &ev_frz)) else { return };
    assert_eq!(l2.state, EscrowState::Frozen);

    assert_eq!(expect_ok(apply_escrow_event(&l2, &ev_rel)), Some(l2.clone()));
    assert_eq!(expect_ok(apply_escrow_event(&l2, &ev_frz)), Some(l2.clone()));
    assert!(apply_escrow_event(&l2, &make_event("ev-rel-frz", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("ev-ref-frz", ActionKind::Refund, 100)).is_err());

    assert!(apply_escrow_event(&l2, &make_event("ev-unfrz-bad", ActionKind::Unfreeze, 5)).is_err());
    let Some(l3) = expect_ok(apply_escrow_event(&l2, &make_event("ev-unfrz", ActionKind::Unfreeze, 0))) else { return };
    assert_eq!(l3.state, EscrowState::Funded);

    let ev_close = make_event("ev-close", ActionKind::Refund, 700);
    let Some(l4) = expect_ok(apply_escrow_event(&l3, &ev_close)) else { return };
    assert_eq!(l4.state, EscrowState::Closed);
    assert_eq!(expect_ok(apply_escrow_event(&l4, &ev_close)), Some(l4.clone()));
    assert!(apply_escrow_event(&l4, &make_event("ev-after", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("ev-frz-closed", ActionKind::Freeze, 0)).is_err());
}

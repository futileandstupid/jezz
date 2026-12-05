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

fn must_open(principal_cents: i64) -> EscrowLedger {
    let res = open_escrow(principal_cents);
    assert!(res.is_ok());
    if let Ok(ledger) = res {
        return ledger;
    }
    EscrowLedger {
        principal_cents: 0,
        held_cents: 0,
        released_cents: 0,
        refunded_cents: 0,
        state: EscrowState::Closed,
        applied_event_ids: Vec::new(),
    }
}

fn must_apply(ledger: &EscrowLedger, event: &EscrowEvent) -> EscrowLedger {
    let res = apply_escrow_event(ledger, event);
    assert!(res.is_ok());
    if let Ok(next) = res {
        return next;
    }
    ledger.clone()
}

fn assert_conserves(ledger: &EscrowLedger, expected_principal: i64) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        expected_principal
    );
    assert_eq!(ledger.principal_cents, expected_principal);
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-500).is_err());

    let l0 = must_open(10_000);
    assert_eq!(l0.state, EscrowState::Funded);
    assert_eq!(l0.held_cents, 10_000);
    assert_conserves(&l0, 10_000);

    let l1 = must_apply(&l0, &make_event("rel-1", ActionKind::Release, 4_000));
    assert_eq!(l1.state, EscrowState::Funded);
    assert_eq!(l1.held_cents, 6_000);
    assert_eq!(l1.released_cents, 4_000);
    assert_conserves(&l1, 10_000);

    let l2 = must_apply(&l1, &make_event("frz-1", ActionKind::Freeze, 0));
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_conserves(&l2, 10_000);

    let l3 = must_apply(&l2, &make_event("unfrz-1", ActionKind::Unfreeze, 0));
    assert_eq!(l3.state, EscrowState::Funded);
    assert_conserves(&l3, 10_000);

    let l4 = must_apply(&l3, &make_event("ref-1", ActionKind::Refund, 2_500));
    assert_eq!(l4.state, EscrowState::Funded);
    assert_eq!(l4.held_cents, 3_500);
    assert_eq!(l4.refunded_cents, 2_500);
    assert_conserves(&l4, 10_000);

    assert!(apply_escrow_event(&l4, &make_event("over", ActionKind::Release, 3_501)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("zero-rel", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("neg-ref", ActionKind::Refund, -1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("nz-frz", ActionKind::Freeze, 100)).is_err());

    let l5 = must_apply(&l4, &make_event("rel-2", ActionKind::Release, 3_500));
    assert_eq!(l5.state, EscrowState::Closed);
    assert_eq!(l5.held_cents, 0);
    assert_eq!(l5.released_cents, 7_500);
    assert_eq!(l5.refunded_cents, 2_500);
    assert_conserves(&l5, 10_000);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let l0 = must_open(5_000);
    let e_rel = make_event("evt-1", ActionKind::Release, 1_500);
    let l1 = must_apply(&l0, &e_rel);
    assert_eq!(apply_escrow_event(&l1, &e_rel), Ok(l1.clone()));

    let e_frz = make_event("evt-frz", ActionKind::Freeze, 0);
    let l2 = must_apply(&l1, &e_frz);
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_eq!(apply_escrow_event(&l2, &e_rel), Ok(l2.clone()));
    assert_eq!(apply_escrow_event(&l2, &e_frz), Ok(l2.clone()));
    assert!(apply_escrow_event(&l2, &make_event("evt-2", ActionKind::Release, 500)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-3", ActionKind::Refund, 500)).is_err());

    let l3 = must_apply(&l2, &make_event("evt-unfrz", ActionKind::Unfreeze, 0));
    let e_close = make_event("evt-close", ActionKind::Refund, 3_500);
    let l4 = must_apply(&l3, &e_close);
    assert_eq!(l4.state, EscrowState::Closed);

    assert_eq!(apply_escrow_event(&l4, &e_close), Ok(l4.clone()));
    assert_eq!(apply_escrow_event(&l4, &e_rel), Ok(l4.clone()));
    assert!(apply_escrow_event(&l4, &make_event("evt-4", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-5", ActionKind::Refund, 1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-6", ActionKind::Freeze, 0)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-7", ActionKind::Unfreeze, 0)).is_err());
}

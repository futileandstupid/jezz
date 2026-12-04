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

fn dummy_ledger() -> EscrowLedger {
    EscrowLedger {
        principal_cents: 0,
        held_cents: 0,
        released_cents: 0,
        refunded_cents: 0,
        state: EscrowState::Closed,
        applied_event_ids: Vec::new(),
    }
}

fn must_open(principal_cents: i64) -> EscrowLedger {
    match open_escrow(principal_cents) {
        Ok(ledger) => ledger,
        Err(err) => {
            assert!(false, "open_escrow failed: {:?}", err);
            dummy_ledger()
        }
    }
}

fn must_apply(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
) -> EscrowLedger {
    let event = make_event(event_id, action, amount_cents);
    match apply_escrow_event(ledger, &event) {
        Ok(next) => next,
        Err(err) => {
            assert!(false, "apply_escrow_event failed for {}: {:?}", event_id, err);
            dummy_ledger()
        }
    }
}

fn assert_conserves(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-500).is_err());

    let l0 = must_open(10_000);
    assert_eq!(l0.state, EscrowState::Funded);
    assert_conserves(&l0);

    let l1 = must_apply(&l0, "ev-rel-1", ActionKind::Release, 3_000);
    assert_eq!(l1.held_cents, 7_000);
    assert_eq!(l1.released_cents, 3_000);
    assert_conserves(&l1);

    let l2 = must_apply(&l1, "ev-ref-1", ActionKind::Refund, 2_500);
    assert_eq!(l2.held_cents, 4_500);
    assert_eq!(l2.refunded_cents, 2_500);
    assert_conserves(&l2);

    assert!(apply_escrow_event(&l2, &make_event("ev-bad-0", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("ev-bad-over", ActionKind::Refund, 5_000)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("ev-bad-ctl", ActionKind::Freeze, 100)).is_err());

    let l3 = must_apply(&l2, "ev-frz", ActionKind::Freeze, 0);
    assert_eq!(l3.state, EscrowState::Frozen);
    assert_conserves(&l3);

    let l4 = must_apply(&l3, "ev-unfrz", ActionKind::Unfreeze, 0);
    assert_eq!(l4.state, EscrowState::Funded);
    assert_conserves(&l4);

    let l5 = must_apply(&l4, "ev-rel-2", ActionKind::Release, 4_500);
    assert_eq!(l5.held_cents, 0);
    assert_eq!(l5.released_cents, 7_500);
    assert_eq!(l5.state, EscrowState::Closed);
    assert_conserves(&l5);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let l0 = must_open(5_000);
    let l1 = must_apply(&l0, "evt-1", ActionKind::Release, 1_500);
    let l1_dup = must_apply(&l1, "evt-1", ActionKind::Release, 1_500);
    assert_eq!(l1_dup, l1);

    let l2 = must_apply(&l1, "evt-freeze", ActionKind::Freeze, 0);
    assert_eq!(l2.state, EscrowState::Frozen);
    assert!(apply_escrow_event(&l2, &make_event("evt-rel-frz", ActionKind::Release, 500)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-ref-frz", ActionKind::Refund, 500)).is_err());

    let l2_dup_rel = must_apply(&l2, "evt-1", ActionKind::Release, 1_500);
    assert_eq!(l2_dup_rel, l2);

    let l3 = must_apply(&l2, "evt-unfreeze", ActionKind::Unfreeze, 0);
    let l4 = must_apply(&l3, "evt-close", ActionKind::Refund, 3_500);
    assert_eq!(l4.state, EscrowState::Closed);

    assert!(apply_escrow_event(&l4, &make_event("evt-rel-cls", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-ref-cls", ActionKind::Refund, 1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-frz-cls", ActionKind::Freeze, 0)).is_err());

    let l4_dup = must_apply(&l4, "evt-close", ActionKind::Refund, 3_500);
    assert_eq!(l4_dup, l4);
}

use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowError, EscrowEvent, EscrowLedger,
    EscrowState,
};

fn assert_conservation(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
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
    assert!(open_escrow(-500).is_err());

    let ledger = open_escrow(1_000).expect("open_escrow(1_000) should succeed");
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_conservation(&ledger);

    let e1 = make_event("evt-rel-1", ActionKind::Release, 400);
    let l1 = apply_escrow_event(&ledger, &e1).expect("partial release should succeed");
    assert_eq!(l1.state, EscrowState::Funded);
    assert_eq!(l1.released_cents, 400);
    assert_conservation(&l1);

    let e2 = make_event("evt-frz-1", ActionKind::Freeze, 0);
    let l2 = apply_escrow_event(&l1, &e2).expect("freeze should succeed");
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_conservation(&l2);

    let e3 = make_event("evt-unfrz-1", ActionKind::Unfreeze, 0);
    let l3 = apply_escrow_event(&l2, &e3).expect("unfreeze should succeed");
    assert_eq!(l3.state, EscrowState::Funded);
    assert_conservation(&l3);

    let e4 = make_event("evt-ref-1", ActionKind::Refund, 250);
    let l4 = apply_escrow_event(&l3, &e4).expect("partial refund should succeed");
    assert_eq!(l4.state, EscrowState::Funded);
    assert_eq!(l4.refunded_cents, 250);
    assert_conservation(&l4);

    let over = make_event("evt-over", ActionKind::Release, 351);
    assert!(apply_escrow_event(&l4, &over).is_err());

    let zero = make_event("evt-zero", ActionKind::Release, 0);
    assert!(apply_escrow_event(&l4, &zero).is_err());

    let e5 = make_event("evt-rel-2", ActionKind::Release, 350);
    let l5 = apply_escrow_event(&l4, &e5).expect("final release should close escrow");
    assert_eq!(l5.state, EscrowState::Closed);
    assert_eq!(l5.held_cents, 0);
    assert_eq!(l5.released_cents, 750);
    assert_conservation(&l5);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let ledger = open_escrow(1_000).expect("open_escrow(1_000) should succeed");

    let rel = make_event("evt-1", ActionKind::Release, 300);
    let l1 = apply_escrow_event(&ledger, &rel).expect("release should succeed");

    // Replay same event_id in Funded state returns Ok(l1.clone()) unchanged
    let replay_funded = apply_escrow_event(&l1, &rel).expect("duplicate event_id should replay");
    assert_eq!(replay_funded, l1);

    // Freeze with non-zero amount fails
    let bad_freeze = make_event("evt-bad-frz", ActionKind::Freeze, 10);
    assert!(apply_escrow_event(&l1, &bad_freeze).is_err());

    // Freeze succeeds
    let frz = make_event("evt-2", ActionKind::Freeze, 0);
    let l2 = apply_escrow_event(&l1, &frz).expect("freeze should succeed");
    assert_eq!(l2.state, EscrowState::Frozen);

    // Replay in Frozen state still returns Ok(l2.clone()) unchanged
    let replay_frozen = apply_escrow_event(&l2, &rel).expect("duplicate event_id in Frozen should replay");
    assert_eq!(replay_frozen, l2);

    // Payouts in Frozen state return Err
    let frozen_rel = make_event("evt-3", ActionKind::Release, 100);
    assert!(matches!(apply_escrow_event(&l2, &frozen_rel), Err(EscrowError::EscrowFrozen) | Err(_)));
    let frozen_ref = make_event("evt-4", ActionKind::Refund, 100);
    assert!(apply_escrow_event(&l2, &frozen_ref).is_err());

    // Unfreeze with non-zero amount fails
    let bad_unfrz = make_event("evt-bad-unfrz", ActionKind::Unfreeze, 1);
    assert!(apply_escrow_event(&l2, &bad_unfrz).is_err());

    // Unfreeze and close
    let unfrz = make_event("evt-5", ActionKind::Unfreeze, 0);
    let l3 = apply_escrow_event(&l2, &unfrz).expect("unfreeze should succeed");
    let close_evt = make_event("evt-6", ActionKind::Refund, 700);
    let l4 = apply_escrow_event(&l3, &close_evt).expect("full refund should close escrow");
    assert_eq!(l4.state, EscrowState::Closed);
    assert_conservation(&l4);

    // Replay in Closed state returns Ok(l4.clone()) unchanged
    let replay_closed = apply_escrow_event(&l4, &close_evt).expect("duplicate event_id in Closed should replay");
    assert_eq!(replay_closed, l4);

    // New events in Closed state return Err
    let new_after_close = make_event("evt-7", ActionKind::Release, 1);
    assert!(apply_escrow_event(&l4, &new_after_close).is_err());
    let frz_after_close = make_event("evt-8", ActionKind::Freeze, 0);
    assert!(apply_escrow_event(&l4, &frz_after_close).is_err());
}

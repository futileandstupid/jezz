use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn assert_conserved(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
}

fn event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

#[test]
fn open_escrow_valid_and_invalid_principals() {
    let ledger = open_escrow(10_000).expect("valid principal should open");
    assert_eq!(ledger.principal_cents, 10_000);
    assert_eq!(ledger.held_cents, 10_000);
    assert_eq!(ledger.released_cents, 0);
    assert_eq!(ledger.refunded_cents, 0);
    assert_eq!(ledger.state, EscrowState::Funded);
    assert!(ledger.applied_event_ids.is_empty());
    assert_conserved(&ledger);

    assert_eq!(open_escrow(0), Err(EscrowError::InvalidPrincipal));
    assert_eq!(open_escrow(-500), Err(EscrowError::InvalidPrincipal));
    assert_eq!(open_escrow(i64::MIN), Err(EscrowError::InvalidPrincipal));
}

#[test]
fn partial_release_then_full_refund_closes_escrow() {
    let l0 = open_escrow(10_000).expect("open");

    let l1 = apply_escrow_event(&l0, &event("e1", ActionKind::Release, 4_000)).expect("release");
    assert_eq!(l1.held_cents, 6_000);
    assert_eq!(l1.released_cents, 4_000);
    assert_eq!(l1.refunded_cents, 0);
    assert_eq!(l1.state, EscrowState::Funded);
    assert_eq!(l1.applied_event_ids, vec!["e1"]);
    assert_conserved(&l1);

    let l2 = apply_escrow_event(&l1, &event("e2", ActionKind::Refund, 6_000)).expect("refund");
    assert_eq!(l2.held_cents, 0);
    assert_eq!(l2.released_cents, 4_000);
    assert_eq!(l2.refunded_cents, 6_000);
    assert_eq!(l2.state, EscrowState::Closed);
    assert_eq!(l2.applied_event_ids, vec!["e1", "e2"]);
    assert_conserved(&l2);
}

#[test]
fn full_release_closes_escrow_directly() {
    let l0 = open_escrow(5_000).expect("open");
    let l1 = apply_escrow_event(&l0, &event("r_all", ActionKind::Release, 5_000)).expect("release");
    assert_eq!(l1.held_cents, 0);
    assert_eq!(l1.released_cents, 5_000);
    assert_eq!(l1.refunded_cents, 0);
    assert_eq!(l1.state, EscrowState::Closed);
    assert_eq!(l1.applied_event_ids, vec!["r_all"]);
    assert_conserved(&l1);
}

#[test]
fn idempotency_across_all_states_and_closed_rejection() {
    let l0 = open_escrow(10_000).expect("open");

    // Funded state idempotency
    let l1 = apply_escrow_event(&l0, &event("e1", ActionKind::Release, 2_000)).expect("e1");
    let l1_dup = apply_escrow_event(&l1, &event("e1", ActionKind::Release, 2_000)).expect("dup");
    assert_eq!(l1_dup, l1);

    // Frozen state idempotency
    let l2 = apply_escrow_event(&l1, &event("f1", ActionKind::Freeze, 0)).expect("f1");
    assert_eq!(l2.state, EscrowState::Frozen);
    let l2_dup_e1 = apply_escrow_event(&l2, &event("e1", ActionKind::Release, 2_000)).expect("dup in frozen");
    assert_eq!(l2_dup_e1, l2);
    let l2_dup_f1 = apply_escrow_event(&l2, &event("f1", ActionKind::Freeze, 0)).expect("dup f1");
    assert_eq!(l2_dup_f1, l2);

    // Unfreeze and close
    let l3 = apply_escrow_event(&l2, &event("u1", ActionKind::Unfreeze, 0)).expect("u1");
    let l4 = apply_escrow_event(&l3, &event("e2", ActionKind::Refund, 8_000)).expect("e2");
    assert_eq!(l4.state, EscrowState::Closed);

    // Closed state idempotency
    let l4_dup = apply_escrow_event(&l4, &event("e2", ActionKind::Refund, 8_000)).expect("dup in closed");
    assert_eq!(l4_dup, l4);

    // New event in Closed state is rejected
    assert_eq!(
        apply_escrow_event(&l4, &event("e3", ActionKind::Release, 100)),
        Err(EscrowError::EscrowClosed)
    );
    assert_eq!(
        apply_escrow_event(&l4, &event("f2", ActionKind::Freeze, 0)),
        Err(EscrowError::EscrowClosed)
    );
}

#[test]
fn freeze_and_unfreeze_lifecycle_and_validation() {
    let l0 = open_escrow(5_000).expect("open");

    // Unfreeze while Funded fails
    assert_eq!(
        apply_escrow_event(&l0, &event("u0", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidStateTransition)
    );

    // Freeze/Unfreeze with non-zero amount fails
    assert_eq!(
        apply_escrow_event(&l0, &event("f_bad", ActionKind::Freeze, 100)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&l0, &event("u_bad", ActionKind::Unfreeze, -1)),
        Err(EscrowError::InvalidAmount)
    );

    // Freeze succeeds
    let l1 = apply_escrow_event(&l0, &event("f1", ActionKind::Freeze, 0)).expect("freeze");
    assert_eq!(l1.state, EscrowState::Frozen);
    assert_conserved(&l1);

    // Double freeze fails
    assert_eq!(
        apply_escrow_event(&l1, &event("f2", ActionKind::Freeze, 0)),
        Err(EscrowError::InvalidStateTransition)
    );

    // Payouts blocked while Frozen
    assert_eq!(
        apply_escrow_event(&l1, &event("r1", ActionKind::Release, 1_000)),
        Err(EscrowError::InvalidStateTransition)
    );
    assert_eq!(
        apply_escrow_event(&l1, &event("rf1", ActionKind::Refund, 1_000)),
        Err(EscrowError::InvalidStateTransition)
    );

    // Unfreeze succeeds and payouts resume
    let l2 = apply_escrow_event(&l1, &event("u1", ActionKind::Unfreeze, 0)).expect("unfreeze");
    assert_eq!(l2.state, EscrowState::Funded);
    let l3 = apply_escrow_event(&l2, &event("r2", ActionKind::Release, 1_000)).expect("release");
    assert_eq!(l3.held_cents, 4_000);
    assert_eq!(l3.released_cents, 1_000);
    assert_conserved(&l3);
}

#[test]
fn payout_validation_and_overflow_protection() {
    let l0 = open_escrow(5_000).expect("open");

    // Non-positive payout amounts
    assert_eq!(
        apply_escrow_event(&l0, &event("r_zero", ActionKind::Release, 0)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&l0, &event("rf_neg", ActionKind::Refund, -10)),
        Err(EscrowError::InvalidAmount)
    );

    // Exceeding held_cents
    assert_eq!(
        apply_escrow_event(&l0, &event("r_over", ActionKind::Release, 5_001)),
        Err(EscrowError::InsufficientFunds)
    );
    assert_eq!(
        apply_escrow_event(&l0, &event("rf_over", ActionKind::Refund, 5_001)),
        Err(EscrowError::InsufficientFunds)
    );

    // Checked arithmetic overflow
    let overflow_release_ledger = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: i64::MAX,
        refunded_cents: 0,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(&overflow_release_ledger, &event("ov1", ActionKind::Release, 1)),
        Err(EscrowError::Overflow)
    );

    let overflow_refund_ledger = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: 0,
        refunded_cents: i64::MAX,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(&overflow_refund_ledger, &event("ov2", ActionKind::Refund, 1)),
        Err(EscrowError::Overflow)
    );
}

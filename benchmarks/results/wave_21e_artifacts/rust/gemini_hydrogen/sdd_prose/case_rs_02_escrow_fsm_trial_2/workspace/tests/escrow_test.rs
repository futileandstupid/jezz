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

fn assert_conserved(ledger: &EscrowLedger) {
    let total = ledger
        .held_cents
        .checked_add(ledger.released_cents)
        .and_then(|v| v.checked_add(ledger.refunded_cents));
    assert_eq!(total, Some(ledger.principal_cents));
    assert!(ledger.principal_cents > 0);
    assert!(ledger.held_cents >= 0);
    assert!(ledger.released_cents >= 0);
    assert!(ledger.refunded_cents >= 0);
}

#[test]
fn open_escrow_valid_principal() {
    let ledger = open_escrow(10_000).expect("valid positive principal should succeed");
    assert_eq!(ledger.principal_cents, 10_000);
    assert_eq!(ledger.held_cents, 10_000);
    assert_eq!(ledger.released_cents, 0);
    assert_eq!(ledger.refunded_cents, 0);
    assert_eq!(ledger.state, EscrowState::Funded);
    assert!(ledger.applied_event_ids.is_empty());
    assert_conserved(&ledger);
}

#[test]
fn open_escrow_rejects_non_positive_principal() {
    for invalid in [0, -1, -500, i64::MIN] {
        assert_eq!(open_escrow(invalid), Err(EscrowError::InvalidPrincipal(invalid)));
    }
}

#[test]
fn partial_release_followed_by_full_refund_closes_escrow() {
    let l0 = open_escrow(10_000).expect("open");

    let l1 = apply_escrow_event(&l0, &make_event("evt-1", ActionKind::Release, 4_000))
        .expect("partial release");
    assert_eq!(l1.held_cents, 6_000);
    assert_eq!(l1.released_cents, 4_000);
    assert_eq!(l1.refunded_cents, 0);
    assert_eq!(l1.state, EscrowState::Funded);
    assert_eq!(l1.applied_event_ids, vec!["evt-1"]);
    assert_conserved(&l1);

    let l2 = apply_escrow_event(&l1, &make_event("evt-2", ActionKind::Refund, 6_000))
        .expect("remaining refund");
    assert_eq!(l2.held_cents, 0);
    assert_eq!(l2.released_cents, 4_000);
    assert_eq!(l2.refunded_cents, 6_000);
    assert_eq!(l2.state, EscrowState::Closed);
    assert_eq!(l2.applied_event_ids, vec!["evt-1", "evt-2"]);
    assert_conserved(&l2);
}

#[test]
fn full_release_immediately_closes_escrow() {
    let l0 = open_escrow(2_500).expect("open");
    let l1 = apply_escrow_event(&l0, &make_event("evt-full", ActionKind::Release, 2_500))
        .expect("full release");
    assert_eq!(l1.held_cents, 0);
    assert_eq!(l1.released_cents, 2_500);
    assert_eq!(l1.refunded_cents, 0);
    assert_eq!(l1.state, EscrowState::Closed);
    assert_conserved(&l1);
}

#[test]
fn freeze_and_unfreeze_lifecycle_and_payout_blocking() {
    let l0 = open_escrow(5_000).expect("open");

    let l1 = apply_escrow_event(&l0, &make_event("evt-f1", ActionKind::Freeze, 0))
        .expect("freeze funded");
    assert_eq!(l1.state, EscrowState::Frozen);
    assert_eq!(l1.held_cents, 5_000);
    assert_eq!(l1.applied_event_ids, vec!["evt-f1"]);
    assert_conserved(&l1);

    assert_eq!(
        apply_escrow_event(&l1, &make_event("evt-r1", ActionKind::Release, 1_000)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Release,
        })
    );
    assert_eq!(
        apply_escrow_event(&l1, &make_event("evt-rf1", ActionKind::Refund, 1_000)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Refund,
        })
    );

    let l2 = apply_escrow_event(&l1, &make_event("evt-u1", ActionKind::Unfreeze, 0))
        .expect("unfreeze frozen");
    assert_eq!(l2.state, EscrowState::Funded);
    assert_eq!(l2.held_cents, 5_000);
    assert_eq!(l2.applied_event_ids, vec!["evt-f1", "evt-u1"]);

    let l3 = apply_escrow_event(&l2, &make_event("evt-r1", ActionKind::Release, 1_000))
        .expect("release after unfreeze");
    assert_eq!(l3.held_cents, 4_000);
    assert_eq!(l3.released_cents, 1_000);
    assert_eq!(l3.state, EscrowState::Funded);
    assert_conserved(&l3);
}

#[test]
fn control_events_reject_non_zero_amounts_and_invalid_states() {
    let funded = open_escrow(5_000).expect("open");
    let frozen = apply_escrow_event(&funded, &make_event("evt-f", ActionKind::Freeze, 0))
        .expect("freeze");

    for amount in [1, -1, 500] {
        assert_eq!(
            apply_escrow_event(&funded, &make_event("evt-bad-f", ActionKind::Freeze, amount)),
            Err(EscrowError::InvalidAmount(amount))
        );
        assert_eq!(
            apply_escrow_event(
                &frozen,
                &make_event("evt-bad-u", ActionKind::Unfreeze, amount)
            ),
            Err(EscrowError::InvalidAmount(amount))
        );
    }

    assert_eq!(
        apply_escrow_event(&funded, &make_event("evt-u-funded", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Funded,
            action: ActionKind::Unfreeze,
        })
    );
    assert_eq!(
        apply_escrow_event(&frozen, &make_event("evt-f-frozen", ActionKind::Freeze, 0)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Freeze,
        })
    );
}

#[test]
fn payout_rejects_out_of_bounds_amounts() {
    let funded = open_escrow(5_000).expect("open");
    for amount in [0, -100, 5_001] {
        assert_eq!(
            apply_escrow_event(&funded, &make_event("evt-rel", ActionKind::Release, amount)),
            Err(EscrowError::InvalidAmount(amount))
        );
        assert_eq!(
            apply_escrow_event(&funded, &make_event("evt-ref", ActionKind::Refund, amount)),
            Err(EscrowError::InvalidAmount(amount))
        );
    }
}

#[test]
fn idempotent_duplicate_event_id_in_all_states() {
    let l0 = open_escrow(5_000).expect("open");
    let funded = apply_escrow_event(&l0, &make_event("evt-dup", ActionKind::Release, 1_000))
        .expect("release");
    assert_eq!(
        apply_escrow_event(&funded, &make_event("evt-dup", ActionKind::Refund, 999_999)),
        Ok(funded.clone())
    );

    let frozen = apply_escrow_event(&funded, &make_event("evt-f", ActionKind::Freeze, 0))
        .expect("freeze");
    assert_eq!(
        apply_escrow_event(&frozen, &make_event("evt-f", ActionKind::Freeze, 0)),
        Ok(frozen.clone())
    );
    assert_eq!(
        apply_escrow_event(&frozen, &make_event("evt-dup", ActionKind::Release, 1_000)),
        Ok(frozen.clone())
    );

    let unfrozen = apply_escrow_event(&frozen, &make_event("evt-u", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &make_event("evt-close", ActionKind::Refund, 4_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);
    assert_eq!(
        apply_escrow_event(&closed, &make_event("evt-close", ActionKind::Refund, 4_000)),
        Ok(closed.clone())
    );
    assert_eq!(
        apply_escrow_event(&closed, &make_event("evt-dup", ActionKind::Release, 1_000)),
        Ok(closed.clone())
    );
}

#[test]
fn closed_ledger_rejects_new_events() {
    let l0 = open_escrow(1_000).expect("open");
    let closed = apply_escrow_event(&l0, &make_event("evt-close", ActionKind::Release, 1_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    for (id, action, amount) in [
        ("evt-new-1", ActionKind::Release, 1),
        ("evt-new-2", ActionKind::Refund, 1),
        ("evt-new-3", ActionKind::Freeze, 0),
        ("evt-new-4", ActionKind::Unfreeze, 0),
    ] {
        assert_eq!(
            apply_escrow_event(&closed, &make_event(id, action, amount)),
            Err(EscrowError::LedgerClosed)
        );
    }
}

#[test]
fn i64_max_principal_and_checked_arithmetic_safety() {
    let l0 = open_escrow(i64::MAX).expect("open i64::MAX");
    let half = i64::MAX / 2;
    let rem = i64::MAX - half;

    let l1 = apply_escrow_event(&l0, &make_event("evt-half", ActionKind::Release, half))
        .expect("release half");
    assert_eq!(l1.held_cents, rem);
    assert_eq!(l1.released_cents, half);
    assert_eq!(l1.state, EscrowState::Funded);
    assert_conserved(&l1);

    let l2 = apply_escrow_event(&l1, &make_event("evt-rem", ActionKind::Refund, rem))
        .expect("refund remaining");
    assert_eq!(l2.held_cents, 0);
    assert_eq!(l2.released_cents, half);
    assert_eq!(l2.refunded_cents, rem);
    assert_eq!(l2.state, EscrowState::Closed);
    assert_conserved(&l2);
}

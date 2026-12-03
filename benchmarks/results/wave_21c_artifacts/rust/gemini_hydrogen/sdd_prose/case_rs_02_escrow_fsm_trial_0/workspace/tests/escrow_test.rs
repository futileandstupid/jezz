use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowState, apply_escrow_event, open_escrow,
};

fn ev(id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: id.to_string(),
        action,
        amount_cents,
    }
}

#[test]
fn open_escrow_accepts_positive_principal_and_rejects_non_positive() {
    let ledger = open_escrow(10_000).expect("positive principal should succeed");
    assert_eq!(ledger.principal_cents, 10_000);
    assert_eq!(ledger.held_cents, 10_000);
    assert_eq!(ledger.released_cents, 0);
    assert_eq!(ledger.refunded_cents, 0);
    assert_eq!(ledger.state, EscrowState::Funded);
    assert!(ledger.applied_event_ids.is_empty());

    assert_eq!(open_escrow(0), Err(EscrowError::InvalidPrincipal));
    assert_eq!(open_escrow(-500), Err(EscrowError::InvalidPrincipal));
}

#[test]
fn partial_release_and_full_refund_conserve_cents_and_close_escrow() {
    let ledger = open_escrow(10_000).expect("open escrow");

    let after_release = apply_escrow_event(&ledger, &ev("ev-1", ActionKind::Release, 4_000))
        .expect("partial release should succeed");
    assert_eq!(after_release.held_cents, 6_000);
    assert_eq!(after_release.released_cents, 4_000);
    assert_eq!(after_release.refunded_cents, 0);
    assert_eq!(after_release.state, EscrowState::Funded);
    assert_eq!(after_release.applied_event_ids, vec!["ev-1"]);
    assert_eq!(
        after_release.held_cents + after_release.released_cents + after_release.refunded_cents,
        after_release.principal_cents
    );

    let after_refund = apply_escrow_event(&after_release, &ev("ev-2", ActionKind::Refund, 6_000))
        .expect("full remaining refund should close escrow");
    assert_eq!(after_refund.held_cents, 0);
    assert_eq!(after_refund.released_cents, 4_000);
    assert_eq!(after_refund.refunded_cents, 6_000);
    assert_eq!(after_refund.state, EscrowState::Closed);
    assert_eq!(after_refund.applied_event_ids, vec!["ev-1", "ev-2"]);
    assert_eq!(
        after_refund.held_cents + after_refund.released_cents + after_refund.refunded_cents,
        after_refund.principal_cents
    );
}

#[test]
fn idempotent_replay_across_all_states_and_closed_rejects_new_events() {
    let ledger = open_escrow(5_000).expect("open escrow");

    // Replay in Funded state
    let funded_after = apply_escrow_event(&ledger, &ev("ev-rel", ActionKind::Release, 2_000))
        .expect("release");
    let funded_replay = apply_escrow_event(&funded_after, &ev("ev-rel", ActionKind::Release, 2_000))
        .expect("duplicate in funded should be idempotent");
    assert_eq!(funded_replay, funded_after);

    // Replay in Frozen state
    let frozen = apply_escrow_event(&funded_after, &ev("ev-frz", ActionKind::Freeze, 0))
        .expect("freeze");
    let frozen_replay = apply_escrow_event(&frozen, &ev("ev-frz", ActionKind::Freeze, 0))
        .expect("duplicate in frozen should be idempotent");
    assert_eq!(frozen_replay, frozen);
    let earlier_replay = apply_escrow_event(&frozen, &ev("ev-rel", ActionKind::Release, 2_000))
        .expect("earlier event replay in frozen should be idempotent");
    assert_eq!(earlier_replay, frozen);

    // Unfreeze and close
    let unfrozen = apply_escrow_event(&frozen, &ev("ev-unfrz", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &ev("ev-close", ActionKind::Refund, 3_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    // Replay in Closed state (even with different action/amount on same event_id)
    let closed_replay = apply_escrow_event(&closed, &ev("ev-close", ActionKind::Refund, 3_000))
        .expect("duplicate in closed should be idempotent");
    assert_eq!(closed_replay, closed);

    // New event on Closed ledger is rejected
    assert_eq!(
        apply_escrow_event(&closed, &ev("ev-new", ActionKind::Release, 1)),
        Err(EscrowError::ClosedState)
    );
    assert_eq!(
        apply_escrow_event(&closed, &ev("ev-new-frz", ActionKind::Freeze, 0)),
        Err(EscrowError::ClosedState)
    );
}

#[test]
fn freeze_and_unfreeze_transitions_and_guards() {
    let funded = open_escrow(5_000).expect("open escrow");

    // Unfreeze on Funded is invalid
    assert_eq!(
        apply_escrow_event(&funded, &ev("ev-bad-unfrz", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidStateTransition)
    );

    // Non-zero control event amounts are rejected
    assert_eq!(
        apply_escrow_event(&funded, &ev("ev-bad-amt", ActionKind::Freeze, 100)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&funded, &ev("ev-bad-neg", ActionKind::Unfreeze, -1)),
        Err(EscrowError::InvalidAmount)
    );

    // Freeze transitions Funded -> Frozen
    let frozen = apply_escrow_event(&funded, &ev("ev-frz", ActionKind::Freeze, 0))
        .expect("freeze should succeed");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(frozen.held_cents, 5_000);

    // Freeze on Frozen is invalid
    assert_eq!(
        apply_escrow_event(&frozen, &ev("ev-frz-2", ActionKind::Freeze, 0)),
        Err(EscrowError::InvalidStateTransition)
    );

    // Payouts are blocked while Frozen
    assert_eq!(
        apply_escrow_event(&frozen, &ev("ev-rel", ActionKind::Release, 1_000)),
        Err(EscrowError::FrozenState)
    );
    assert_eq!(
        apply_escrow_event(&frozen, &ev("ev-ref", ActionKind::Refund, 1_000)),
        Err(EscrowError::FrozenState)
    );

    // Unfreeze with non-zero amount is rejected
    assert_eq!(
        apply_escrow_event(&frozen, &ev("ev-unfrz-bad", ActionKind::Unfreeze, 1)),
        Err(EscrowError::InvalidAmount)
    );

    // Unfreeze restores Funded
    let unfrozen = apply_escrow_event(&frozen, &ev("ev-unfrz", ActionKind::Unfreeze, 0))
        .expect("unfreeze should succeed");
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_eq!(unfrozen.held_cents, 5_000);
}

#[test]
fn out_of_bounds_payout_amounts_are_rejected() {
    let funded = open_escrow(5_000).expect("open escrow");

    assert_eq!(
        apply_escrow_event(&funded, &ev("ev-zero", ActionKind::Release, 0)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&funded, &ev("ev-neg", ActionKind::Refund, -10)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&funded, &ev("ev-over", ActionKind::Release, 5_001)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&funded, &ev("ev-over-ref", ActionKind::Refund, 5_001)),
        Err(EscrowError::InvalidAmount)
    );
}

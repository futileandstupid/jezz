use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowState, apply_escrow_event, open_escrow,
};

fn event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

#[test]
fn open_escrow_valid_and_invalid_principals() {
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
fn partial_and_full_payouts_conserve_cents_and_close_when_zero() {
    let ledger = open_escrow(10_000).expect("open escrow");

    let after_release = apply_escrow_event(&ledger, &event("rel-1", ActionKind::Release, 4_000))
        .expect("partial release should succeed");
    assert_eq!(after_release.held_cents, 6_000);
    assert_eq!(after_release.released_cents, 4_000);
    assert_eq!(after_release.refunded_cents, 0);
    assert_eq!(after_release.state, EscrowState::Funded);
    assert_eq!(after_release.applied_event_ids, vec!["rel-1"]);
    assert_eq!(
        after_release.principal_cents,
        after_release.held_cents + after_release.released_cents + after_release.refunded_cents
    );

    let after_refund = apply_escrow_event(&after_release, &event("ref-1", ActionKind::Refund, 6_000))
        .expect("final refund should close ledger");
    assert_eq!(after_refund.held_cents, 0);
    assert_eq!(after_refund.released_cents, 4_000);
    assert_eq!(after_refund.refunded_cents, 6_000);
    assert_eq!(after_refund.state, EscrowState::Closed);
    assert_eq!(after_refund.applied_event_ids, vec!["rel-1", "ref-1"]);
    assert_eq!(
        after_refund.principal_cents,
        after_refund.held_cents + after_refund.released_cents + after_refund.refunded_cents
    );
}

#[test]
fn duplicate_event_id_is_idempotent_across_all_states() {
    let funded = open_escrow(5_000).expect("open escrow");
    let funded_after_rel = apply_escrow_event(&funded, &event("evt-1", ActionKind::Release, 2_000))
        .expect("release in funded");

    // Duplicate in Funded state (even with different payload)
    let replay_funded = apply_escrow_event(
        &funded_after_rel,
        &event("evt-1", ActionKind::Refund, 9_999),
    )
    .expect("duplicate event in funded must be idempotent");
    assert_eq!(replay_funded, funded_after_rel);

    // Duplicate in Frozen state
    let frozen = apply_escrow_event(&funded_after_rel, &event("frz-1", ActionKind::Freeze, 0))
        .expect("freeze");
    let replay_frozen = apply_escrow_event(&frozen, &event("frz-1", ActionKind::Freeze, 100))
        .expect("duplicate event in frozen must be idempotent");
    assert_eq!(replay_frozen, frozen);

    // Unfreeze and close, then test duplicate in Closed state
    let unfrozen = apply_escrow_event(&frozen, &event("unfrz-1", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &event("rel-final", ActionKind::Release, 3_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    let replay_closed = apply_escrow_event(&closed, &event("rel-final", ActionKind::Release, 3_000))
        .expect("duplicate event in closed must be idempotent");
    assert_eq!(replay_closed, closed);
}

#[test]
fn freeze_and_unfreeze_validation_and_state_guards() {
    let funded = open_escrow(5_000).expect("open escrow");

    // Unfreeze when Funded fails
    assert_eq!(
        apply_escrow_event(&funded, &event("unfrz-bad", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidState)
    );

    // Freeze with non-zero amount fails
    assert_eq!(
        apply_escrow_event(&funded, &event("frz-amt", ActionKind::Freeze, 10)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&funded, &event("frz-neg", ActionKind::Freeze, -1)),
        Err(EscrowError::InvalidAmount)
    );

    // Freeze with zero amount succeeds
    let frozen = apply_escrow_event(&funded, &event("frz-ok", ActionKind::Freeze, 0))
        .expect("freeze with zero amount");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(frozen.held_cents, 5_000);

    // Freeze when already Frozen fails
    assert_eq!(
        apply_escrow_event(&frozen, &event("frz-2", ActionKind::Freeze, 0)),
        Err(EscrowError::InvalidState)
    );

    // Unfreeze with non-zero amount fails
    assert_eq!(
        apply_escrow_event(&frozen, &event("unfrz-amt", ActionKind::Unfreeze, 5)),
        Err(EscrowError::InvalidAmount)
    );

    // Unfreeze with zero amount succeeds
    let unfrozen = apply_escrow_event(&frozen, &event("unfrz-ok", ActionKind::Unfreeze, 0))
        .expect("unfreeze with zero amount");
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_eq!(unfrozen.held_cents, 5_000);
}

#[test]
fn frozen_closed_and_payout_amount_rejections() {
    let funded = open_escrow(5_000).expect("open escrow");

    // Invalid payout amounts in Funded state
    assert_eq!(
        apply_escrow_event(&funded, &event("rel-zero", ActionKind::Release, 0)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&funded, &event("ref-neg", ActionKind::Refund, -100)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&funded, &event("rel-over", ActionKind::Release, 5_001)),
        Err(EscrowError::InsufficientHeldFunds)
    );
    assert_eq!(
        apply_escrow_event(&funded, &event("ref-over", ActionKind::Refund, 5_001)),
        Err(EscrowError::InsufficientHeldFunds)
    );

    // Frozen rejects Release and Refund
    let frozen = apply_escrow_event(&funded, &event("frz-1", ActionKind::Freeze, 0)).expect("freeze");
    assert_eq!(
        apply_escrow_event(&frozen, &event("rel-frz", ActionKind::Release, 1_000)),
        Err(EscrowError::InvalidState)
    );
    assert_eq!(
        apply_escrow_event(&frozen, &event("ref-frz", ActionKind::Refund, 1_000)),
        Err(EscrowError::InvalidState)
    );

    // Closed rejects all new events
    let closed = apply_escrow_event(&funded, &event("rel-all", ActionKind::Release, 5_000))
        .expect("full release closes ledger");
    assert_eq!(closed.state, EscrowState::Closed);
    for (id, action, amt) in [
        ("new-rel", ActionKind::Release, 100),
        ("new-ref", ActionKind::Refund, 100),
        ("new-frz", ActionKind::Freeze, 0),
        ("new-unfrz", ActionKind::Unfreeze, 0),
    ] {
        assert_eq!(
            apply_escrow_event(&closed, &event(id, action, amt)),
            Err(EscrowError::ClosedLedger)
        );
    }
}

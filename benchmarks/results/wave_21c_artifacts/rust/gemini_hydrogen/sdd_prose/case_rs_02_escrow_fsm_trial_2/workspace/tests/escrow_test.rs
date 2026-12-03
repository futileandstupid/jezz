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
    assert_eq!(
        ledger.principal_cents,
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    );
}

#[test]
fn test_open_escrow_valid_and_invalid_principals() {
    let ledger = open_escrow(10_000).expect("positive principal should succeed");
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
fn test_partial_release_and_full_refund_closes_escrow() {
    let l0 = open_escrow(10_000).expect("open");
    assert_conserved(&l0);

    let l1 = apply_escrow_event(&l0, &make_event("evt-1", ActionKind::Release, 4_000))
        .expect("partial release");
    assert_eq!(l1.held_cents, 6_000);
    assert_eq!(l1.released_cents, 4_000);
    assert_eq!(l1.refunded_cents, 0);
    assert_eq!(l1.state, EscrowState::Funded);
    assert_eq!(l1.applied_event_ids, vec!["evt-1".to_string()]);
    assert_conserved(&l1);

    let l2 = apply_escrow_event(&l1, &make_event("evt-2", ActionKind::Refund, 6_000))
        .expect("full refund");
    assert_eq!(l2.held_cents, 0);
    assert_eq!(l2.released_cents, 4_000);
    assert_eq!(l2.refunded_cents, 6_000);
    assert_eq!(l2.state, EscrowState::Closed);
    assert_eq!(
        l2.applied_event_ids,
        vec!["evt-1".to_string(), "evt-2".to_string()]
    );
    assert_conserved(&l2);
}

#[test]
fn test_freeze_unfreeze_and_invalid_control_transitions() {
    let l0 = open_escrow(5_000).expect("open");

    // Unfreeze on Funded fails
    assert_eq!(
        apply_escrow_event(&l0, &make_event("evt-bad-unfreeze", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidStateTransition)
    );

    // Non-zero Freeze / Unfreeze fails
    assert_eq!(
        apply_escrow_event(&l0, &make_event("evt-bad-amt", ActionKind::Freeze, 100)),
        Err(EscrowError::InvalidAmount)
    );
    assert_eq!(
        apply_escrow_event(&l0, &make_event("evt-bad-amt-2", ActionKind::Freeze, -1)),
        Err(EscrowError::InvalidAmount)
    );

    // Freeze succeeds
    let frozen = apply_escrow_event(&l0, &make_event("evt-freeze", ActionKind::Freeze, 0))
        .expect("freeze");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_conserved(&frozen);

    // Freeze while Frozen fails
    assert_eq!(
        apply_escrow_event(&frozen, &make_event("evt-freeze-2", ActionKind::Freeze, 0)),
        Err(EscrowError::InvalidStateTransition)
    );

    // Non-zero Unfreeze while Frozen fails
    assert_eq!(
        apply_escrow_event(&frozen, &make_event("evt-bad-unfreeze-amt", ActionKind::Unfreeze, 1)),
        Err(EscrowError::InvalidAmount)
    );

    // Payouts while Frozen fail
    assert_eq!(
        apply_escrow_event(&frozen, &make_event("evt-rel", ActionKind::Release, 1_000)),
        Err(EscrowError::InvalidStateTransition)
    );
    assert_eq!(
        apply_escrow_event(&frozen, &make_event("evt-ref", ActionKind::Refund, 1_000)),
        Err(EscrowError::InvalidStateTransition)
    );

    // Unfreeze succeeds and allows subsequent payout
    let unfrozen = apply_escrow_event(&frozen, &make_event("evt-unfreeze", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_conserved(&unfrozen);

    let after_release = apply_escrow_event(&unfrozen, &make_event("evt-rel-2", ActionKind::Release, 1_000))
        .expect("release after unfreeze");
    assert_eq!(after_release.held_cents, 4_000);
    assert_eq!(after_release.released_cents, 1_000);
    assert_eq!(after_release.state, EscrowState::Funded);
    assert_conserved(&after_release);
}

#[test]
fn test_payout_out_of_bounds() {
    let l0 = open_escrow(5_000).expect("open");

    for action in [ActionKind::Release, ActionKind::Refund] {
        assert_eq!(
            apply_escrow_event(&l0, &make_event("evt-zero", action, 0)),
            Err(EscrowError::InvalidAmount)
        );
        assert_eq!(
            apply_escrow_event(&l0, &make_event("evt-neg", action, -100)),
            Err(EscrowError::InvalidAmount)
        );
        assert_eq!(
            apply_escrow_event(&l0, &make_event("evt-over", action, 5_001)),
            Err(EscrowError::InvalidAmount)
        );
    }
}

#[test]
fn test_idempotency_in_all_states_and_closed_rejection() {
    let l0 = open_escrow(3_000).expect("open");
    let funded = apply_escrow_event(&l0, &make_event("evt-rel", ActionKind::Release, 1_000))
        .expect("release");

    // Replay in Funded state
    let replayed_funded = apply_escrow_event(&funded, &make_event("evt-rel", ActionKind::Release, 1_000))
        .expect("idempotent funded");
    assert_eq!(replayed_funded, funded);

    // Freeze and replay in Frozen state
    let frozen = apply_escrow_event(&funded, &make_event("evt-freeze", ActionKind::Freeze, 0))
        .expect("freeze");
    let replayed_frozen = apply_escrow_event(&frozen, &make_event("evt-freeze", ActionKind::Freeze, 0))
        .expect("idempotent frozen");
    assert_eq!(replayed_frozen, frozen);

    // Unfreeze and close
    let unfrozen = apply_escrow_event(&frozen, &make_event("evt-unfreeze", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &make_event("evt-close", ActionKind::Refund, 2_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);
    assert_conserved(&closed);

    // Replay in Closed state
    let replayed_closed = apply_escrow_event(&closed, &make_event("evt-close", ActionKind::Refund, 2_000))
        .expect("idempotent closed");
    assert_eq!(replayed_closed, closed);

    // New events in Closed state are rejected
    for action in [
        ActionKind::Release,
        ActionKind::Refund,
        ActionKind::Freeze,
        ActionKind::Unfreeze,
    ] {
        let amount = match action {
            ActionKind::Release | ActionKind::Refund => 1,
            ActionKind::Freeze | ActionKind::Unfreeze => 0,
        };
        assert_eq!(
            apply_escrow_event(&closed, &make_event("evt-new", action, amount)),
            Err(EscrowError::ClosedEscrow)
        );
    }
}

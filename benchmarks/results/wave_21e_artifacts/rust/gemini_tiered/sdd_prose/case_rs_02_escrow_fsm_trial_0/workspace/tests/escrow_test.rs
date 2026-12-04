use std::error::Error;

use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn evt(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn assert_conserved(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
}

#[test]
fn open_escrow_valid_and_invalid_principals() {
    let ledger = open_escrow(10_000).expect("valid positive principal should succeed");
    assert_eq!(ledger.principal_cents, 10_000);
    assert_eq!(ledger.held_cents, 10_000);
    assert_eq!(ledger.released_cents, 0);
    assert_eq!(ledger.refunded_cents, 0);
    assert_eq!(ledger.state, EscrowState::Funded);
    assert!(ledger.applied_event_ids.is_empty());
    assert_conserved(&ledger);

    assert_eq!(open_escrow(0), Err(EscrowError::InvalidPrincipal(0)));
    assert_eq!(open_escrow(-500), Err(EscrowError::InvalidPrincipal(-500)));
    assert_eq!(
        open_escrow(i64::MIN),
        Err(EscrowError::InvalidPrincipal(i64::MIN))
    );
}

#[test]
fn partial_and_full_payouts_conserve_funds_and_close() {
    let ledger = open_escrow(10_000).expect("open");
    let after_release = apply_escrow_event(&ledger, &evt("evt-1", ActionKind::Release, 4_000))
        .expect("partial release");
    assert_eq!(after_release.held_cents, 6_000);
    assert_eq!(after_release.released_cents, 4_000);
    assert_eq!(after_release.refunded_cents, 0);
    assert_eq!(after_release.state, EscrowState::Funded);
    assert_eq!(after_release.applied_event_ids, vec!["evt-1"]);
    assert_conserved(&after_release);

    let after_partial_refund =
        apply_escrow_event(&after_release, &evt("evt-2", ActionKind::Refund, 2_500))
            .expect("partial refund");
    assert_eq!(after_partial_refund.held_cents, 3_500);
    assert_eq!(after_partial_refund.released_cents, 4_000);
    assert_eq!(after_partial_refund.refunded_cents, 2_500);
    assert_eq!(after_partial_refund.state, EscrowState::Funded);
    assert_conserved(&after_partial_refund);

    let closed = apply_escrow_event(&after_partial_refund, &evt("evt-3", ActionKind::Refund, 3_500))
        .expect("final refund closes escrow");
    assert_eq!(closed.held_cents, 0);
    assert_eq!(closed.released_cents, 4_000);
    assert_eq!(closed.refunded_cents, 6_000);
    assert_eq!(closed.state, EscrowState::Closed);
    assert_eq!(closed.applied_event_ids, vec!["evt-1", "evt-2", "evt-3"]);
    assert_conserved(&closed);
}

#[test]
fn payout_rejects_non_positive_or_excessive_amounts() {
    let ledger = open_escrow(5_000).expect("open");

    for action in [ActionKind::Release, ActionKind::Refund] {
        assert_eq!(
            apply_escrow_event(&ledger, &evt("e0", action, 0)),
            Err(EscrowError::InvalidAmount(0))
        );
        assert_eq!(
            apply_escrow_event(&ledger, &evt("eneg", action, -100)),
            Err(EscrowError::InvalidAmount(-100))
        );
        assert_eq!(
            apply_escrow_event(&ledger, &evt("eover", action, 5_001)),
            Err(EscrowError::InvalidAmount(5_001))
        );
    }
}

#[test]
fn freeze_unfreeze_lifecycle_and_validation() {
    let ledger = open_escrow(5_000).expect("open");

    assert_eq!(
        apply_escrow_event(&ledger, &evt("bad-freeze", ActionKind::Freeze, 100)),
        Err(EscrowError::InvalidAmount(100))
    );
    assert_eq!(
        apply_escrow_event(&ledger, &evt("bad-unfreeze", ActionKind::Unfreeze, -1)),
        Err(EscrowError::InvalidAmount(-1))
    );

    let frozen = apply_escrow_event(&ledger, &evt("f1", ActionKind::Freeze, 0)).expect("freeze");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(frozen.held_cents, 5_000);
    assert_conserved(&frozen);

    // Repeated Freeze with 0 amount succeeds and records event_id.
    let frozen_again =
        apply_escrow_event(&frozen, &evt("f2", ActionKind::Freeze, 0)).expect("re-freeze");
    assert_eq!(frozen_again.state, EscrowState::Frozen);
    assert_eq!(frozen_again.applied_event_ids, vec!["f1", "f2"]);

    // Payouts blocked while Frozen.
    assert_eq!(
        apply_escrow_event(&frozen, &evt("r1", ActionKind::Release, 1_000)),
        Err(EscrowError::EscrowFrozen)
    );
    assert_eq!(
        apply_escrow_event(&frozen, &evt("ref1", ActionKind::Refund, 1_000)),
        Err(EscrowError::EscrowFrozen)
    );

    let unfrozen =
        apply_escrow_event(&frozen_again, &evt("u1", ActionKind::Unfreeze, 0)).expect("unfreeze");
    assert_eq!(unfrozen.state, EscrowState::Funded);

    // Repeated Unfreeze while Funded succeeds and records event_id.
    let unfrozen_again =
        apply_escrow_event(&unfrozen, &evt("u2", ActionKind::Unfreeze, 0)).expect("re-unfreeze");
    assert_eq!(unfrozen_again.state, EscrowState::Funded);
    assert_eq!(
        unfrozen_again.applied_event_ids,
        vec!["f1", "f2", "u1", "u2"]
    );

    let released =
        apply_escrow_event(&unfrozen_again, &evt("r2", ActionKind::Release, 1_000))
            .expect("release after unfreeze");
    assert_eq!(released.held_cents, 4_000);
    assert_eq!(released.released_cents, 1_000);
    assert_conserved(&released);
}

#[test]
fn closed_escrow_rejects_all_new_events() {
    let ledger = open_escrow(1_000).expect("open");
    let closed = apply_escrow_event(&ledger, &evt("close", ActionKind::Release, 1_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    for (idx, action) in [
        ActionKind::Release,
        ActionKind::Refund,
        ActionKind::Freeze,
        ActionKind::Unfreeze,
    ]
    .into_iter()
    .enumerate()
    {
        let amount = if matches!(action, ActionKind::Release | ActionKind::Refund) {
            1
        } else {
            0
        };
        assert_eq!(
            apply_escrow_event(&closed, &evt(&format!("new-{idx}"), action, amount)),
            Err(EscrowError::EscrowClosed)
        );
    }
}

#[test]
fn idempotent_replay_succeeds_in_all_states() {
    let funded = open_escrow(2_000).expect("open");
    let funded_after_r1 =
        apply_escrow_event(&funded, &evt("evt-1", ActionKind::Release, 500)).expect("r1");
    // Replay in Funded state with altered action/amount.
    let replay_funded = apply_escrow_event(
        &funded_after_r1,
        &evt("evt-1", ActionKind::Refund, 9_999),
    )
    .expect("idempotent in Funded");
    assert_eq!(replay_funded, funded_after_r1);

    let frozen =
        apply_escrow_event(&funded_after_r1, &evt("evt-f", ActionKind::Freeze, 0)).expect("freeze");
    let replay_frozen =
        apply_escrow_event(&frozen, &evt("evt-1", ActionKind::Release, 100))
            .expect("idempotent in Frozen");
    assert_eq!(replay_frozen, frozen);

    let unfrozen =
        apply_escrow_event(&frozen, &evt("evt-u", ActionKind::Unfreeze, 0)).expect("unfreeze");
    let closed =
        apply_escrow_event(&unfrozen, &evt("evt-close", ActionKind::Refund, 1_500))
            .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    let replay_closed =
        apply_escrow_event(&closed, &evt("evt-close", ActionKind::Freeze, 42))
            .expect("idempotent in Closed");
    assert_eq!(replay_closed, closed);
}

#[test]
fn immutability_overflow_and_error_traits() {
    let ledger = open_escrow(1_000).expect("open");
    let snapshot = ledger.clone();
    let next = apply_escrow_event(&ledger, &evt("e1", ActionKind::Release, 400)).expect("release");
    assert_eq!(ledger, snapshot);
    assert_ne!(next, ledger);

    let extreme = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 100,
        released_cents: i64::MAX,
        refunded_cents: 0,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(&extreme, &evt("ovf", ActionKind::Release, 1)),
        Err(EscrowError::ArithmeticOverflow)
    );

    let err: Box<dyn Error> = Box::new(EscrowError::EscrowFrozen);
    assert!(!err.to_string().is_empty());
    assert!(!EscrowError::InvalidPrincipal(-1).to_string().is_empty());
    assert!(!EscrowError::EscrowClosed.to_string().is_empty());
    assert!(!EscrowError::InvalidAmount(0).to_string().is_empty());
    assert!(!EscrowError::ArithmeticOverflow.to_string().is_empty());
}

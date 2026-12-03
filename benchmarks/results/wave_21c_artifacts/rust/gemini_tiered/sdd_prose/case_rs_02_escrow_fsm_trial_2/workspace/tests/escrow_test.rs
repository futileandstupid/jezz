use std::error::Error;

use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn evt(id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: id.to_string(),
        action,
        amount_cents,
    }
}

fn assert_conserved(ledger: &EscrowLedger) {
    assert!(ledger.held_cents >= 0);
    assert!(ledger.released_cents >= 0);
    assert!(ledger.refunded_cents >= 0);
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
}

#[test]
fn open_escrow_accepts_positive_principals() {
    for &principal in &[1, 10_000, i64::MAX] {
        let ledger = open_escrow(principal).expect("positive principal should succeed");
        assert_eq!(ledger.principal_cents, principal);
        assert_eq!(ledger.held_cents, principal);
        assert_eq!(ledger.released_cents, 0);
        assert_eq!(ledger.refunded_cents, 0);
        assert_eq!(ledger.state, EscrowState::Funded);
        assert!(ledger.applied_event_ids.is_empty());
        assert_conserved(&ledger);
    }
}

#[test]
fn open_escrow_rejects_non_positive_principals() {
    for &principal in &[0, -1, -500, i64::MIN] {
        let err = open_escrow(principal).expect_err("non-positive principal should fail");
        assert_eq!(err, EscrowError::InvalidPrincipal { principal_cents: principal });
    }
}

#[test]
fn partial_release_then_remaining_refund_closes_escrow() {
    let ledger = open_escrow(10_000).expect("open");
    assert_conserved(&ledger);

    let ledger = apply_escrow_event(&ledger, &evt("evt-1", ActionKind::Release, 6_000))
        .expect("partial release");
    assert_eq!(ledger.held_cents, 4_000);
    assert_eq!(ledger.released_cents, 6_000);
    assert_eq!(ledger.refunded_cents, 0);
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_eq!(ledger.applied_event_ids, vec!["evt-1"]);
    assert_conserved(&ledger);

    let ledger = apply_escrow_event(&ledger, &evt("evt-2", ActionKind::Refund, 4_000))
        .expect("remaining refund");
    assert_eq!(ledger.held_cents, 0);
    assert_eq!(ledger.released_cents, 6_000);
    assert_eq!(ledger.refunded_cents, 4_000);
    assert_eq!(ledger.state, EscrowState::Closed);
    assert_eq!(ledger.applied_event_ids, vec!["evt-1", "evt-2"]);
    assert_conserved(&ledger);
}

#[test]
fn single_shot_full_release_and_full_refund_close_escrow() {
    let l1 = open_escrow(2_500).expect("open");
    let l1 = apply_escrow_event(&l1, &evt("rel-all", ActionKind::Release, 2_500))
        .expect("full release");
    assert_eq!(l1.state, EscrowState::Closed);
    assert_eq!(l1.held_cents, 0);
    assert_eq!(l1.released_cents, 2_500);
    assert_conserved(&l1);

    let l2 = open_escrow(2_500).expect("open");
    let l2 = apply_escrow_event(&l2, &evt("ref-all", ActionKind::Refund, 2_500))
        .expect("full refund");
    assert_eq!(l2.state, EscrowState::Closed);
    assert_eq!(l2.held_cents, 0);
    assert_eq!(l2.refunded_cents, 2_500);
    assert_conserved(&l2);
}

#[test]
fn payout_validation_rejects_zero_negative_and_excess_amounts() {
    let ledger = open_escrow(5_000).expect("open");

    for action in [ActionKind::Release, ActionKind::Refund] {
        for &bad_amount in &[0, -1, -10, 5_001] {
            let err = apply_escrow_event(&ledger, &evt("bad-amt", action, bad_amount))
                .expect_err("invalid payout amount");
            assert_eq!(
                err,
                EscrowError::InvalidPayoutAmount {
                    amount_cents: bad_amount,
                    held_cents: 5_000,
                }
            );
        }
    }
}

#[test]
fn freeze_and_unfreeze_workflows_and_validation() {
    let funded = open_escrow(5_000).expect("open");

    // Cannot unfreeze while Funded
    assert_eq!(
        apply_escrow_event(&funded, &evt("unfrz-early", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Funded,
            action: ActionKind::Unfreeze,
        })
    );

    // Non-zero admin amounts rejected while Funded
    for action in [ActionKind::Freeze, ActionKind::Unfreeze] {
        for &bad_amt in &[100, -1] {
            assert_eq!(
                apply_escrow_event(&funded, &evt("bad-admin", action, bad_amt)),
                Err(EscrowError::NonZeroAdministrativeAmount {
                    action,
                    amount_cents: bad_amt,
                })
            );
        }
    }

    // Freeze Funded -> Frozen
    let frozen = apply_escrow_event(&funded, &evt("frz-1", ActionKind::Freeze, 0))
        .expect("freeze succeeds");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(frozen.held_cents, 5_000);
    assert_eq!(frozen.applied_event_ids, vec!["frz-1"]);
    assert_conserved(&frozen);

    // Non-zero admin amounts rejected while Frozen
    for action in [ActionKind::Freeze, ActionKind::Unfreeze] {
        for &bad_amt in &[100, -1] {
            assert_eq!(
                apply_escrow_event(&frozen, &evt("bad-admin-frozen", action, bad_amt)),
                Err(EscrowError::NonZeroAdministrativeAmount {
                    action,
                    amount_cents: bad_amt,
                })
            );
        }
    }

    // Release, Refund, and Freeze rejected while Frozen
    for action in [ActionKind::Release, ActionKind::Refund, ActionKind::Freeze] {
        let amount = if action == ActionKind::Freeze { 0 } else { 1_000 };
        assert_eq!(
            apply_escrow_event(&frozen, &evt("blocked", action, amount)),
            Err(EscrowError::InvalidStateTransition {
                state: EscrowState::Frozen,
                action,
            })
        );
    }

    // Unfreeze Frozen -> Funded, then payout succeeds
    let unfrozen = apply_escrow_event(&frozen, &evt("unfrz-1", ActionKind::Unfreeze, 0))
        .expect("unfreeze succeeds");
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_eq!(unfrozen.applied_event_ids, vec!["frz-1", "unfrz-1"]);
    assert_conserved(&unfrozen);

    let released = apply_escrow_event(&unfrozen, &evt("rel-1", ActionKind::Release, 2_000))
        .expect("release after unfreeze");
    assert_eq!(released.held_cents, 3_000);
    assert_eq!(released.released_cents, 2_000);
    assert_eq!(released.state, EscrowState::Funded);
    assert_conserved(&released);
}

#[test]
fn idempotent_replay_returns_unchanged_clone_in_any_state() {
    let funded = open_escrow(1_000).expect("open");
    let funded = apply_escrow_event(&funded, &evt("evt-1", ActionKind::Release, 400))
        .expect("release");

    // Replay in Funded state (even with different action/amount)
    let replayed_funded = apply_escrow_event(&funded, &evt("evt-1", ActionKind::Refund, 999))
        .expect("idempotent in Funded");
    assert_eq!(replayed_funded, funded);

    // Replay in Frozen state
    let frozen = apply_escrow_event(&funded, &evt("frz-1", ActionKind::Freeze, 0))
        .expect("freeze");
    let replayed_frozen = apply_escrow_event(&frozen, &evt("frz-1", ActionKind::Release, 100))
        .expect("idempotent in Frozen");
    assert_eq!(replayed_frozen, frozen);

    // Replay in Closed state
    let unfrozen = apply_escrow_event(&frozen, &evt("unfrz-1", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &evt("evt-2", ActionKind::Refund, 600))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    let replayed_closed = apply_escrow_event(&closed, &evt("evt-1", ActionKind::Freeze, 123))
        .expect("idempotent in Closed");
    assert_eq!(replayed_closed, closed);
}

#[test]
fn closed_escrow_rejects_any_new_event() {
    let ledger = open_escrow(1_000).expect("open");
    let closed = apply_escrow_event(&ledger, &evt("close-1", ActionKind::Release, 1_000))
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
        let amount = match action {
            ActionKind::Release | ActionKind::Refund => 1,
            ActionKind::Freeze | ActionKind::Unfreeze => 0,
        };
        let err = apply_escrow_event(&closed, &evt(&format!("new-{idx}"), action, amount))
            .expect_err("closed escrow must reject new events");
        assert_eq!(err, EscrowError::EscrowClosed);
    }
}

#[test]
fn arithmetic_overflow_is_caught_and_error_implements_display_and_std_error() {
    let synthetic_release = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: i64::MAX,
        refunded_cents: 0,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(&synthetic_release, &evt("ovf-rel", ActionKind::Release, 1)),
        Err(EscrowError::ArithmeticOverflow)
    );

    let synthetic_refund = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: 0,
        refunded_cents: i64::MAX,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(&synthetic_refund, &evt("ovf-ref", ActionKind::Refund, 1)),
        Err(EscrowError::ArithmeticOverflow)
    );

    let errors = [
        EscrowError::InvalidPrincipal { principal_cents: 0 },
        EscrowError::EscrowClosed,
        EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Release,
        },
        EscrowError::NonZeroAdministrativeAmount {
            action: ActionKind::Freeze,
            amount_cents: 5,
        },
        EscrowError::InvalidPayoutAmount {
            amount_cents: 20,
            held_cents: 10,
        },
        EscrowError::ArithmeticOverflow,
    ];
    for err in &errors {
        let msg = err.to_string();
        assert!(!msg.is_empty());
        let std_err: &dyn Error = err;
        assert!(std_err.source().is_none());
    }
}

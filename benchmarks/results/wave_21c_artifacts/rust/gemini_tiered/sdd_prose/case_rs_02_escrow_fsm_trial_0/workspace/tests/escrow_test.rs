use std::error::Error;

use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn event(id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: id.to_string(),
        action,
        amount_cents,
    }
}

fn assert_conserves_cents(ledger: &EscrowLedger) {
    assert!(ledger.principal_cents > 0);
    assert!(ledger.held_cents >= 0);
    assert!(ledger.released_cents >= 0);
    assert!(ledger.refunded_cents >= 0);
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

#[test]
fn open_escrow_valid_principals() {
    for principal in [1, 10_000, i64::MAX] {
        let ledger = open_escrow(principal).expect("positive principal should succeed");
        assert_eq!(ledger.principal_cents, principal);
        assert_eq!(ledger.held_cents, principal);
        assert_eq!(ledger.released_cents, 0);
        assert_eq!(ledger.refunded_cents, 0);
        assert_eq!(ledger.state, EscrowState::Funded);
        assert!(ledger.applied_event_ids.is_empty());
        assert_conserves_cents(&ledger);
    }
}

#[test]
fn open_escrow_rejects_non_positive_principals() {
    for principal in [0, -1, -500, i64::MIN] {
        let err = open_escrow(principal).expect_err("non-positive principal must fail");
        assert_eq!(err, EscrowError::InvalidPrincipal(principal));
    }
}

#[test]
fn partial_and_closing_payouts_conserve_cents() {
    let l0 = open_escrow(10_000).unwrap();
    let l1 = apply_escrow_event(&l0, &event("rel-1", ActionKind::Release, 4_000)).unwrap();
    assert_eq!(l1.held_cents, 6_000);
    assert_eq!(l1.released_cents, 4_000);
    assert_eq!(l1.refunded_cents, 0);
    assert_eq!(l1.state, EscrowState::Funded);
    assert_eq!(l1.applied_event_ids, vec!["rel-1"]);
    assert_conserves_cents(&l1);

    let l2 = apply_escrow_event(&l1, &event("ref-1", ActionKind::Refund, 2_500)).unwrap();
    assert_eq!(l2.held_cents, 3_500);
    assert_eq!(l2.released_cents, 4_000);
    assert_eq!(l2.refunded_cents, 2_500);
    assert_eq!(l2.state, EscrowState::Funded);
    assert_eq!(l2.applied_event_ids, vec!["rel-1", "ref-1"]);
    assert_conserves_cents(&l2);

    let l3 = apply_escrow_event(&l2, &event("rel-2", ActionKind::Release, 3_500)).unwrap();
    assert_eq!(l3.held_cents, 0);
    assert_eq!(l3.released_cents, 7_500);
    assert_eq!(l3.refunded_cents, 2_500);
    assert_eq!(l3.state, EscrowState::Closed);
    assert_eq!(l3.applied_event_ids, vec!["rel-1", "ref-1", "rel-2"]);
    assert_conserves_cents(&l3);
}

#[test]
fn single_step_full_release_and_full_refund_close_escrow() {
    let l0 = open_escrow(5_000).unwrap();
    let rel_closed = apply_escrow_event(&l0, &event("rel-all", ActionKind::Release, 5_000)).unwrap();
    assert_eq!(rel_closed.state, EscrowState::Closed);
    assert_eq!(rel_closed.held_cents, 0);
    assert_eq!(rel_closed.released_cents, 5_000);
    assert_conserves_cents(&rel_closed);

    let ref_closed = apply_escrow_event(&l0, &event("ref-all", ActionKind::Refund, 5_000)).unwrap();
    assert_eq!(ref_closed.state, EscrowState::Closed);
    assert_eq!(ref_closed.held_cents, 0);
    assert_eq!(ref_closed.refunded_cents, 5_000);
    assert_conserves_cents(&ref_closed);
}

#[test]
fn payouts_reject_out_of_bounds_amounts() {
    let l0 = open_escrow(1_000).unwrap();
    for action in [ActionKind::Release, ActionKind::Refund] {
        for amount in [0, -10, 1_001] {
            let err = apply_escrow_event(&l0, &event("bad-amt", action, amount)).unwrap_err();
            assert_eq!(
                err,
                EscrowError::InvalidAmount {
                    action,
                    amount_cents: amount,
                    held_cents: 1_000,
                }
            );
        }
    }
}

#[test]
fn freeze_and_unfreeze_transitions_and_guards() {
    let funded = open_escrow(5_000).unwrap();

    // Unfreeze while Funded is invalid state
    assert_eq!(
        apply_escrow_event(&funded, &event("unfrz-early", ActionKind::Unfreeze, 0)).unwrap_err(),
        EscrowError::InvalidState {
            state: EscrowState::Funded,
            action: ActionKind::Unfreeze,
        }
    );

    // Non-zero amounts on Freeze/Unfreeze in Funded state
    for action in [ActionKind::Freeze, ActionKind::Unfreeze] {
        for amount in [1, -1] {
            assert_eq!(
                apply_escrow_event(&funded, &event("bad-toggle", action, amount)).unwrap_err(),
                EscrowError::InvalidAmount {
                    action,
                    amount_cents: amount,
                    held_cents: 5_000,
                }
            );
        }
    }

    let frozen = apply_escrow_event(&funded, &event("frz-1", ActionKind::Freeze, 0)).unwrap();
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(frozen.held_cents, 5_000);
    assert_eq!(frozen.applied_event_ids, vec!["frz-1"]);

    // Freeze, Release, Refund while Frozen return InvalidState
    for action in [ActionKind::Freeze, ActionKind::Release, ActionKind::Refund] {
        let amt = if action == ActionKind::Freeze { 0 } else { 100 };
        assert_eq!(
            apply_escrow_event(&frozen, &event("blocked", action, amt)).unwrap_err(),
            EscrowError::InvalidState {
                state: EscrowState::Frozen,
                action,
            }
        );
    }

    // Non-zero amounts on Freeze/Unfreeze in Frozen state
    for action in [ActionKind::Freeze, ActionKind::Unfreeze] {
        for amount in [1, -1] {
            assert_eq!(
                apply_escrow_event(&frozen, &event("bad-toggle-frozen", action, amount))
                    .unwrap_err(),
                EscrowError::InvalidAmount {
                    action,
                    amount_cents: amount,
                    held_cents: 5_000,
                }
            );
        }
    }

    let unfrozen = apply_escrow_event(&frozen, &event("unfrz-1", ActionKind::Unfreeze, 0)).unwrap();
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_eq!(unfrozen.applied_event_ids, vec!["frz-1", "unfrz-1"]);

    let closed = apply_escrow_event(&unfrozen, &event("ref-all", ActionKind::Refund, 5_000)).unwrap();
    assert_eq!(closed.state, EscrowState::Closed);
    assert_conserves_cents(&closed);
}

#[test]
fn idempotent_replay_across_all_states() {
    let l0 = open_escrow(10_000).unwrap();
    let l1 = apply_escrow_event(&l0, &event("rel-1", ActionKind::Release, 4_000)).unwrap();

    // Replay in Funded state (even with different action/amount)
    assert_eq!(
        apply_escrow_event(&l1, &event("rel-1", ActionKind::Refund, 9_999)).unwrap(),
        l1
    );

    let l2 = apply_escrow_event(&l1, &event("frz-1", ActionKind::Freeze, 0)).unwrap();
    // Replay in Frozen state
    assert_eq!(
        apply_escrow_event(&l2, &event("rel-1", ActionKind::Release, 4_000)).unwrap(),
        l2
    );
    assert_eq!(
        apply_escrow_event(&l2, &event("frz-1", ActionKind::Unfreeze, 123)).unwrap(),
        l2
    );

    let l3 = apply_escrow_event(&l2, &event("unfrz-1", ActionKind::Unfreeze, 0)).unwrap();
    let l4 = apply_escrow_event(&l3, &event("ref-final", ActionKind::Refund, 6_000)).unwrap();
    assert_eq!(l4.state, EscrowState::Closed);

    // Replay all prior event_ids in Closed state
    for id in ["rel-1", "frz-1", "unfrz-1", "ref-final"] {
        assert_eq!(
            apply_escrow_event(&l4, &event(id, ActionKind::Release, 1)).unwrap(),
            l4
        );
    }
}

#[test]
fn closed_escrow_rejects_new_events() {
    let l0 = open_escrow(1_000).unwrap();
    let closed = apply_escrow_event(&l0, &event("close", ActionKind::Release, 1_000)).unwrap();
    assert_eq!(closed.state, EscrowState::Closed);

    for action in [
        ActionKind::Release,
        ActionKind::Refund,
        ActionKind::Freeze,
        ActionKind::Unfreeze,
    ] {
        let err = apply_escrow_event(&closed, &event("new-id", action, 0)).unwrap_err();
        assert_eq!(err, EscrowError::EscrowClosed);
    }
}

#[test]
fn checked_arithmetic_overflow_returns_error() {
    let release_overflow_ledger = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: i64::MAX,
        refunded_cents: 0,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(
            &release_overflow_ledger,
            &event("ovf-rel", ActionKind::Release, 1),
        )
        .unwrap_err(),
        EscrowError::ArithmeticOverflow
    );

    let refund_overflow_ledger = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: 0,
        refunded_cents: i64::MAX,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(
            &refund_overflow_ledger,
            &event("ovf-ref", ActionKind::Refund, 1),
        )
        .unwrap_err(),
        EscrowError::ArithmeticOverflow
    );
}

#[test]
fn purity_and_error_traits() {
    let original = open_escrow(2_000).unwrap();
    let snapshot = original.clone();
    let updated = apply_escrow_event(&original, &event("rel-1", ActionKind::Release, 500)).unwrap();
    assert_eq!(original, snapshot);
    assert_ne!(original, updated);

    let errors: Vec<EscrowError> = vec![
        EscrowError::InvalidPrincipal(0),
        EscrowError::EscrowClosed,
        EscrowError::InvalidState {
            state: EscrowState::Frozen,
            action: ActionKind::Release,
        },
        EscrowError::InvalidAmount {
            action: ActionKind::Release,
            amount_cents: 0,
            held_cents: 100,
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

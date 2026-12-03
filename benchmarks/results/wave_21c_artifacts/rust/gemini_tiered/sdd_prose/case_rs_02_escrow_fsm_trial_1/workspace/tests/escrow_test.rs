use std::error::Error;

use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn ev(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn assert_conserved(ledger: &EscrowLedger) {
    assert!(ledger.principal_cents > 0);
    assert!(ledger.held_cents >= 0);
    assert!(ledger.released_cents >= 0);
    assert!(ledger.refunded_cents >= 0);
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
}

#[test]
fn open_escrow_positive_principals() {
    for principal in [1_i64, 10_000, i64::MAX] {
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
    for principal in [0_i64, -1, -500, i64::MIN] {
        assert_eq!(
            open_escrow(principal),
            Err(EscrowError::InvalidPrincipal(principal))
        );
    }
}

#[test]
fn partial_release_and_remaining_refund_closes_escrow() {
    let l0 = open_escrow(1_000).expect("open");
    let l1 = apply_escrow_event(&l0, &ev("ev-1", ActionKind::Release, 400)).expect("release");
    assert_eq!(l1.held_cents, 600);
    assert_eq!(l1.released_cents, 400);
    assert_eq!(l1.refunded_cents, 0);
    assert_eq!(l1.state, EscrowState::Funded);
    assert_conserved(&l1);

    let l2 = apply_escrow_event(&l1, &ev("ev-2", ActionKind::Refund, 600)).expect("refund");
    assert_eq!(l2.held_cents, 0);
    assert_eq!(l2.released_cents, 400);
    assert_eq!(l2.refunded_cents, 600);
    assert_eq!(l2.state, EscrowState::Closed);
    assert_eq!(l2.applied_event_ids, vec!["ev-1", "ev-2"]);
    assert_conserved(&l2);
}

#[test]
fn full_single_release_or_refund_closes_escrow() {
    let l0 = open_escrow(750).expect("open");
    let rel_closed = apply_escrow_event(&l0, &ev("rel-all", ActionKind::Release, 750)).expect("rel");
    assert_eq!(rel_closed.state, EscrowState::Closed);
    assert_eq!(rel_closed.held_cents, 0);
    assert_eq!(rel_closed.released_cents, 750);
    assert_conserved(&rel_closed);

    let ref_closed = apply_escrow_event(&l0, &ev("ref-all", ActionKind::Refund, 750)).expect("ref");
    assert_eq!(ref_closed.state, EscrowState::Closed);
    assert_eq!(ref_closed.held_cents, 0);
    assert_eq!(ref_closed.refunded_cents, 750);
    assert_conserved(&ref_closed);
}

#[test]
fn idempotent_replay_across_funded_frozen_and_closed_states() {
    let l0 = open_escrow(1_000).expect("open");
    let funded = apply_escrow_event(&l0, &ev("ev-1", ActionKind::Release, 250)).expect("release");
    assert_eq!(
        apply_escrow_event(&funded, &ev("ev-1", ActionKind::Release, 250)),
        Ok(funded.clone())
    );

    let frozen = apply_escrow_event(&funded, &ev("ev-freeze", ActionKind::Freeze, 0)).expect("freeze");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(
        apply_escrow_event(&frozen, &ev("ev-1", ActionKind::Release, 250)),
        Ok(frozen.clone())
    );
    assert_eq!(
        apply_escrow_event(&frozen, &ev("ev-freeze", ActionKind::Freeze, 0)),
        Ok(frozen.clone())
    );

    let unfrozen = apply_escrow_event(&frozen, &ev("ev-unfreeze", ActionKind::Unfreeze, 0)).expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &ev("ev-close", ActionKind::Refund, 750)).expect("close");
    assert_eq!(closed.state, EscrowState::Closed);
    assert_eq!(
        apply_escrow_event(&closed, &ev("ev-1", ActionKind::Release, 250)),
        Ok(closed.clone())
    );
    assert_eq!(
        apply_escrow_event(&closed, &ev("ev-close", ActionKind::Refund, 750)),
        Ok(closed.clone())
    );
}

#[test]
fn freeze_and_unfreeze_lifecycle_and_validation() {
    let l0 = open_escrow(500).expect("open");

    assert_eq!(
        apply_escrow_event(&l0, &ev("f-bad-pos", ActionKind::Freeze, 10)),
        Err(EscrowError::InvalidAmount {
            action: ActionKind::Freeze,
            amount_cents: 10,
            held_cents: 500,
        })
    );
    assert_eq!(
        apply_escrow_event(&l0, &ev("f-bad-neg", ActionKind::Freeze, -1)),
        Err(EscrowError::InvalidAmount {
            action: ActionKind::Freeze,
            amount_cents: -1,
            held_cents: 500,
        })
    );
    assert_eq!(
        apply_escrow_event(&l0, &ev("u-redundant", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Funded,
            action: ActionKind::Unfreeze,
        })
    );

    let frozen = apply_escrow_event(&l0, &ev("ev-freeze", ActionKind::Freeze, 0)).expect("freeze");
    assert_eq!(frozen.state, EscrowState::Frozen);

    assert_eq!(
        apply_escrow_event(&frozen, &ev("ev-rel-1", ActionKind::Release, 100)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Release,
        })
    );
    assert_eq!(
        apply_escrow_event(&frozen, &ev("ev-ref-1", ActionKind::Refund, 100)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Refund,
        })
    );
    assert_eq!(
        apply_escrow_event(&frozen, &ev("f-redundant", ActionKind::Freeze, 0)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Freeze,
        })
    );
    assert_eq!(
        apply_escrow_event(&frozen, &ev("u-bad-amt", ActionKind::Unfreeze, 5)),
        Err(EscrowError::InvalidAmount {
            action: ActionKind::Unfreeze,
            amount_cents: 5,
            held_cents: 500,
        })
    );

    let unfrozen = apply_escrow_event(&frozen, &ev("ev-unfreeze", ActionKind::Unfreeze, 0)).expect("unfreeze");
    assert_eq!(unfrozen.state, EscrowState::Funded);

    let after_release = apply_escrow_event(&unfrozen, &ev("ev-rel-2", ActionKind::Release, 100)).expect("release");
    assert_eq!(after_release.held_cents, 400);
    assert_eq!(after_release.released_cents, 100);
    assert_conserved(&after_release);
}

#[test]
fn out_of_range_payout_amounts_and_closed_ledger_rejections() {
    let l0 = open_escrow(500).expect("open");

    for action in [ActionKind::Release, ActionKind::Refund] {
        for bad_amt in [0_i64, -50, 501] {
            assert_eq!(
                apply_escrow_event(&l0, &ev("bad", action, bad_amt)),
                Err(EscrowError::InvalidAmount {
                    action,
                    amount_cents: bad_amt,
                    held_cents: 500,
                })
            );
        }
    }

    let closed = apply_escrow_event(&l0, &ev("ev-close", ActionKind::Release, 500)).expect("close");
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
        let amt = if matches!(action, ActionKind::Release | ActionKind::Refund) {
            1
        } else {
            0
        };
        assert_eq!(
            apply_escrow_event(&closed, &ev(&format!("new-{idx}"), action, amt)),
            Err(EscrowError::LedgerClosed)
        );
    }
}

#[test]
fn arithmetic_overflow_immutability_and_error_traits() {
    let extreme_release = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 100,
        released_cents: i64::MAX,
        refunded_cents: 0,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    let snapshot = extreme_release.clone();
    assert_eq!(
        apply_escrow_event(&extreme_release, &ev("ovf-rel", ActionKind::Release, 1)),
        Err(EscrowError::ArithmeticOverflow)
    );
    assert_eq!(extreme_release, snapshot);

    let extreme_refund = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 100,
        released_cents: 0,
        refunded_cents: i64::MAX,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(&extreme_refund, &ev("ovf-ref", ActionKind::Refund, 1)),
        Err(EscrowError::ArithmeticOverflow)
    );

    let l0 = open_escrow(200).expect("open");
    let l0_snapshot = l0.clone();
    let l1 = apply_escrow_event(&l0, &ev("ok-1", ActionKind::Release, 50)).expect("ok");
    assert_eq!(l0, l0_snapshot);
    assert_ne!(l0, l1);

    let variants = [
        EscrowError::InvalidPrincipal(0),
        EscrowError::LedgerClosed,
        EscrowError::InvalidAmount {
            action: ActionKind::Release,
            amount_cents: 0,
            held_cents: 100,
        },
        EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Release,
        },
        EscrowError::ArithmeticOverflow,
    ];

    for err in variants {
        let msg = err.to_string();
        assert!(!msg.is_empty());
        let std_err: &dyn Error = &err;
        assert!(std_err.source().is_none());
    }
}

use std::error::Error;

use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn assert_conserved(ledger: &EscrowLedger) {
    assert!(ledger.held_cents >= 0);
    assert!(ledger.released_cents >= 0);
    assert!(ledger.refunded_cents >= 0);
    assert_eq!(
        ledger.principal_cents,
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    );
}

fn event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_owned(),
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
    assert_conserved(&ledger);

    for invalid in [0, -1, -500, i64::MIN] {
        assert_eq!(
            open_escrow(invalid),
            Err(EscrowError::InvalidPrincipal {
                principal_cents: invalid,
            })
        );
    }
}

#[test]
fn partial_release_and_remaining_refund_closes_escrow() {
    let ledger = open_escrow(10_000).expect("open escrow");
    let after_release = apply_escrow_event(&ledger, &event("evt-1", ActionKind::Release, 4_000))
        .expect("partial release");

    assert_eq!(after_release.held_cents, 6_000);
    assert_eq!(after_release.released_cents, 4_000);
    assert_eq!(after_release.refunded_cents, 0);
    assert_eq!(after_release.state, EscrowState::Funded);
    assert_eq!(after_release.applied_event_ids, vec!["evt-1"]);
    assert_conserved(&after_release);

    let after_refund =
        apply_escrow_event(&after_release, &event("evt-2", ActionKind::Refund, 6_000))
            .expect("remaining refund");

    assert_eq!(after_refund.held_cents, 0);
    assert_eq!(after_refund.released_cents, 4_000);
    assert_eq!(after_refund.refunded_cents, 6_000);
    assert_eq!(after_refund.state, EscrowState::Closed);
    assert_eq!(after_refund.applied_event_ids, vec!["evt-1", "evt-2"]);
    assert_conserved(&after_refund);
}

#[test]
fn full_single_step_release_and_refund_close_escrow() {
    let ledger_release = open_escrow(5_000).expect("open escrow");
    let closed_release =
        apply_escrow_event(&ledger_release, &event("rel-all", ActionKind::Release, 5_000))
            .expect("full release");
    assert_eq!(closed_release.state, EscrowState::Closed);
    assert_eq!(closed_release.held_cents, 0);
    assert_eq!(closed_release.released_cents, 5_000);
    assert_conserved(&closed_release);

    let ledger_refund = open_escrow(5_000).expect("open escrow");
    let closed_refund =
        apply_escrow_event(&ledger_refund, &event("ref-all", ActionKind::Refund, 5_000))
            .expect("full refund");
    assert_eq!(closed_refund.state, EscrowState::Closed);
    assert_eq!(closed_refund.held_cents, 0);
    assert_eq!(closed_refund.refunded_cents, 5_000);
    assert_conserved(&closed_refund);
}

#[test]
fn release_and_refund_reject_out_of_range_amounts() {
    let ledger = open_escrow(5_000).expect("open escrow");

    for action in [ActionKind::Release, ActionKind::Refund] {
        for amount in [0, -100, 5_001] {
            assert_eq!(
                apply_escrow_event(&ledger, &event("bad-amt", action, amount)),
                Err(EscrowError::InvalidAmount {
                    action,
                    amount_cents: amount,
                    held_cents: 5_000,
                })
            );
        }
    }
}

#[test]
fn freeze_blocks_payouts_until_unfreeze_and_validates_transitions() {
    let ledger = open_escrow(5_000).expect("open escrow");

    assert_eq!(
        apply_escrow_event(&ledger, &event("unfreeze-funded", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Funded,
            action: ActionKind::Unfreeze,
        })
    );

    for bad_amount in [1, -1] {
        assert_eq!(
            apply_escrow_event(&ledger, &event("freeze-bad-amt", ActionKind::Freeze, bad_amount)),
            Err(EscrowError::InvalidAmount {
                action: ActionKind::Freeze,
                amount_cents: bad_amount,
                held_cents: 5_000,
            })
        );
    }

    let frozen = apply_escrow_event(&ledger, &event("freeze-1", ActionKind::Freeze, 0))
        .expect("freeze funded escrow");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(frozen.held_cents, 5_000);
    assert_eq!(frozen.applied_event_ids, vec!["freeze-1"]);
    assert_conserved(&frozen);

    for disallowed in [ActionKind::Freeze, ActionKind::Release, ActionKind::Refund] {
        assert_eq!(
            apply_escrow_event(&frozen, &event("blocked", disallowed, 100)),
            Err(EscrowError::InvalidStateTransition {
                state: EscrowState::Frozen,
                action: disallowed,
            })
        );
    }

    assert_eq!(
        apply_escrow_event(&frozen, &event("unfreeze-bad-amt", ActionKind::Unfreeze, 1)),
        Err(EscrowError::InvalidAmount {
            action: ActionKind::Unfreeze,
            amount_cents: 1,
            held_cents: 5_000,
        })
    );

    let unfrozen = apply_escrow_event(&frozen, &event("unfreeze-1", ActionKind::Unfreeze, 0))
        .expect("unfreeze escrow");
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_eq!(unfrozen.applied_event_ids, vec!["freeze-1", "unfreeze-1"]);

    let released = apply_escrow_event(&unfrozen, &event("rel-1", ActionKind::Release, 2_000))
        .expect("payout after unfreeze");
    assert_eq!(released.held_cents, 3_000);
    assert_eq!(released.released_cents, 2_000);
    assert_conserved(&released);
}

#[test]
fn duplicate_event_id_is_idempotent_in_all_states() {
    let funded = open_escrow(5_000).expect("open escrow");
    let after_partial = apply_escrow_event(&funded, &event("evt-dup", ActionKind::Release, 1_000))
        .expect("partial release");

    let replayed_funded = apply_escrow_event(
        &after_partial,
        &event("evt-dup", ActionKind::Refund, 999_999),
    )
    .expect("replay in funded state");
    assert_eq!(replayed_funded, after_partial);

    let frozen = apply_escrow_event(&after_partial, &event("evt-frz", ActionKind::Freeze, 0))
        .expect("freeze");
    let replayed_frozen =
        apply_escrow_event(&frozen, &event("evt-dup", ActionKind::Release, 500))
            .expect("replay in frozen state");
    assert_eq!(replayed_frozen, frozen);

    let unfrozen = apply_escrow_event(&frozen, &event("evt-unfrz", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &event("evt-close", ActionKind::Refund, 4_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    let replayed_closed =
        apply_escrow_event(&closed, &event("evt-dup", ActionKind::Freeze, 42))
            .expect("replay in closed state");
    assert_eq!(replayed_closed, closed);
}

#[test]
fn closed_escrow_rejects_any_unseen_event() {
    let ledger = open_escrow(3_000).expect("open escrow");
    let closed = apply_escrow_event(&ledger, &event("close", ActionKind::Release, 3_000))
        .expect("close escrow");

    for (idx, action) in [
        ActionKind::Release,
        ActionKind::Refund,
        ActionKind::Freeze,
        ActionKind::Unfreeze,
    ]
    .into_iter()
    .enumerate()
    {
        let ev = event(&format!("new-{idx}"), action, 0);
        assert_eq!(
            apply_escrow_event(&closed, &ev),
            Err(EscrowError::EscrowClosed)
        );
    }
}

#[test]
fn checked_arithmetic_overflow_immutability_and_error_traits() {
    let overflow_release_ledger = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: i64::MAX,
        refunded_cents: 0,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    assert_eq!(
        apply_escrow_event(
            &overflow_release_ledger,
            &event("ovf-rel", ActionKind::Release, 5)
        ),
        Err(EscrowError::ArithmeticOverflow)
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
        apply_escrow_event(
            &overflow_refund_ledger,
            &event("ovf-ref", ActionKind::Refund, 5)
        ),
        Err(EscrowError::ArithmeticOverflow)
    );

    let original = open_escrow(1_000).expect("open escrow");
    let snapshot = original.clone();
    let _ok_next =
        apply_escrow_event(&original, &event("ok-1", ActionKind::Release, 200)).expect("ok");
    assert_eq!(original, snapshot);

    let _err_next = apply_escrow_event(&original, &event("err-1", ActionKind::Release, 2_000));
    assert_eq!(original, snapshot);

    let errors: Vec<EscrowError> = vec![
        EscrowError::InvalidPrincipal { principal_cents: 0 },
        EscrowError::EscrowClosed,
        EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Release,
        },
        EscrowError::InvalidAmount {
            action: ActionKind::Refund,
            amount_cents: 0,
            held_cents: 100,
        },
        EscrowError::ArithmeticOverflow,
    ];

    for err in errors {
        let msg = err.to_string();
        assert!(!msg.is_empty());
        let dyn_err: &dyn Error = &err;
        assert!(dyn_err.source().is_none());
    }
}

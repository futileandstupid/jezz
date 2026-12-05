use std::error::Error;

use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

fn event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_owned(),
        action,
        amount_cents,
    }
}

fn assert_conserves_cents(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
}

#[test]
fn open_escrow_valid_principals() {
    for principal in [1_i64, 10_000_i64, i64::MAX] {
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
    for principal in [0_i64, -1_i64, -500_i64, i64::MIN] {
        let err = open_escrow(principal).expect_err("non-positive principal should fail");
        assert_eq!(err, EscrowError::InvalidPrincipal { principal_cents: principal });
    }
}

#[test]
fn partial_and_full_release_and_refund_conserve_cents_and_close() {
    let initial = open_escrow(10_000).expect("open");

    let after_rel = apply_escrow_event(&initial, &event("rel-1", ActionKind::Release, 4_000))
        .expect("partial release");
    // Input ledger remains unchanged.
    assert_eq!(initial.held_cents, 10_000);
    assert!(initial.applied_event_ids.is_empty());

    assert_eq!(after_rel.held_cents, 6_000);
    assert_eq!(after_rel.released_cents, 4_000);
    assert_eq!(after_rel.refunded_cents, 0);
    assert_eq!(after_rel.state, EscrowState::Funded);
    assert_eq!(after_rel.applied_event_ids, vec!["rel-1"]);
    assert_conserves_cents(&after_rel);

    let after_ref = apply_escrow_event(&after_rel, &event("ref-1", ActionKind::Refund, 6_000))
        .expect("final refund");
    assert_eq!(after_ref.held_cents, 0);
    assert_eq!(after_ref.released_cents, 4_000);
    assert_eq!(after_ref.refunded_cents, 6_000);
    assert_eq!(after_ref.state, EscrowState::Closed);
    assert_eq!(after_ref.applied_event_ids, vec!["rel-1", "ref-1"]);
    assert_conserves_cents(&after_ref);
}

#[test]
fn full_release_closes_escrow() {
    let initial = open_escrow(2_500).expect("open");
    let closed = apply_escrow_event(&initial, &event("rel-full", ActionKind::Release, 2_500))
        .expect("full release");

    assert_eq!(closed.held_cents, 0);
    assert_eq!(closed.released_cents, 2_500);
    assert_eq!(closed.refunded_cents, 0);
    assert_eq!(closed.state, EscrowState::Closed);
    assert_eq!(closed.applied_event_ids, vec!["rel-full"]);
    assert_conserves_cents(&closed);
}

#[test]
fn payout_bounds_are_enforced() {
    let ledger = open_escrow(5_000).expect("open");

    for action in [ActionKind::Release, ActionKind::Refund] {
        for bad_amount in [0_i64, -10_i64, 5_001_i64] {
            let err = apply_escrow_event(&ledger, &event("bad", action, bad_amount))
                .expect_err("out-of-range payout should fail");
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
fn freeze_and_unfreeze_lifecycle_and_validation() {
    let funded = open_escrow(5_000).expect("open");

    // Funded + Unfreeze -> InvalidStateForAction
    let err = apply_escrow_event(&funded, &event("unfrz-early", ActionKind::Unfreeze, 0))
        .expect_err("unfreeze on funded should fail");
    assert_eq!(
        err,
        EscrowError::InvalidStateForAction {
            state: EscrowState::Funded,
            action: ActionKind::Unfreeze,
        }
    );

    // Non-zero amount on Freeze/Unfreeze -> NonZeroAmountForStateAction
    for bad_amount in [100_i64, -1_i64] {
        let err_freeze = apply_escrow_event(&funded, &event("frz-nz", ActionKind::Freeze, bad_amount))
            .expect_err("non-zero freeze should fail");
        assert_eq!(
            err_freeze,
            EscrowError::NonZeroAmountForStateAction {
                action: ActionKind::Freeze,
                amount_cents: bad_amount,
            }
        );
    }

    // Funded -> Frozen
    let frozen = apply_escrow_event(&funded, &event("frz-1", ActionKind::Freeze, 0))
        .expect("freeze funded");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(frozen.held_cents, 5_000);
    assert_eq!(frozen.applied_event_ids, vec!["frz-1"]);

    // Frozen rejects Release, Refund, and double Freeze
    for action in [ActionKind::Release, ActionKind::Refund] {
        let err = apply_escrow_event(&frozen, &event("pay-while-frozen", action, 1_000))
            .expect_err("payout while frozen should fail");
        assert_eq!(
            err,
            EscrowError::InvalidStateForAction {
                state: EscrowState::Frozen,
                action,
            }
        );
    }

    let err_double_freeze = apply_escrow_event(&frozen, &event("frz-2", ActionKind::Freeze, 0))
        .expect_err("double freeze should fail");
    assert_eq!(
        err_double_freeze,
        EscrowError::InvalidStateForAction {
            state: EscrowState::Frozen,
            action: ActionKind::Freeze,
        }
    );

    let err_unfreeze_nz =
        apply_escrow_event(&frozen, &event("unfrz-nz", ActionKind::Unfreeze, 1))
            .expect_err("non-zero unfreeze should fail");
    assert_eq!(
        err_unfreeze_nz,
        EscrowError::NonZeroAmountForStateAction {
            action: ActionKind::Unfreeze,
            amount_cents: 1,
        }
    );

    // Frozen -> Funded
    let unfrozen = apply_escrow_event(&frozen, &event("unfrz-1", ActionKind::Unfreeze, 0))
        .expect("unfreeze frozen");
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_eq!(unfrozen.applied_event_ids, vec!["frz-1", "unfrz-1"]);

    // Payout succeeds after unfreeze
    let released = apply_escrow_event(&unfrozen, &event("rel-after", ActionKind::Release, 1_000))
        .expect("release after unfreeze");
    assert_eq!(released.held_cents, 4_000);
    assert_eq!(released.released_cents, 1_000);
    assert_conserves_cents(&released);
}

#[test]
fn closed_escrow_rejects_all_new_events() {
    let initial = open_escrow(1_000).expect("open");
    let closed = apply_escrow_event(&initial, &event("rel-all", ActionKind::Release, 1_000))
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
        let err = apply_escrow_event(&closed, &event(&format!("new-{idx}"), action, amount))
            .expect_err("closed escrow must reject new events");
        assert_eq!(err, EscrowError::EscrowClosed);
    }
}

#[test]
fn duplicate_event_id_is_idempotent_in_all_states() {
    let funded = open_escrow(3_000).expect("open");
    let after_rel = apply_escrow_event(&funded, &event("evt-1", ActionKind::Release, 1_000))
        .expect("release");

    // Replay in Funded state (even with different payload fields)
    let replay_funded = apply_escrow_event(&after_rel, &event("evt-1", ActionKind::Refund, 999))
        .expect("idempotent in Funded");
    assert_eq!(replay_funded, after_rel);

    // Replay in Frozen state
    let frozen = apply_escrow_event(&after_rel, &event("frz-1", ActionKind::Freeze, 0))
        .expect("freeze");
    let replay_frozen = apply_escrow_event(&frozen, &event("evt-1", ActionKind::Release, 500))
        .expect("idempotent in Frozen");
    assert_eq!(replay_frozen, frozen);

    // Replay in Closed state
    let unfrozen = apply_escrow_event(&frozen, &event("unfrz-1", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &event("ref-all", ActionKind::Refund, 2_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    let replay_closed = apply_escrow_event(&closed, &event("evt-1", ActionKind::Freeze, 0))
        .expect("idempotent in Closed");
    assert_eq!(replay_closed, closed);
}

#[test]
fn overflow_protection_and_error_trait_compliance() {
    let synthetic_release_overflow = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: i64::MAX,
        refunded_cents: 0,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    let err_rel = apply_escrow_event(
        &synthetic_release_overflow,
        &event("ovf-rel", ActionKind::Release, 1),
    )
    .expect_err("released_cents overflow must fail");
    assert_eq!(err_rel, EscrowError::ArithmeticOverflow);

    let synthetic_refund_overflow = EscrowLedger {
        principal_cents: i64::MAX,
        held_cents: 10,
        released_cents: 0,
        refunded_cents: i64::MAX,
        state: EscrowState::Funded,
        applied_event_ids: Vec::new(),
    };
    let err_ref = apply_escrow_event(
        &synthetic_refund_overflow,
        &event("ovf-ref", ActionKind::Refund, 1),
    )
    .expect_err("refunded_cents overflow must fail");
    assert_eq!(err_ref, EscrowError::ArithmeticOverflow);

    let variants = [
        EscrowError::InvalidPrincipal { principal_cents: 0 },
        EscrowError::EscrowClosed,
        EscrowError::InvalidStateForAction {
            state: EscrowState::Frozen,
            action: ActionKind::Release,
        },
        EscrowError::NonZeroAmountForStateAction {
            action: ActionKind::Freeze,
            amount_cents: 5,
        },
        EscrowError::InvalidPayoutAmount {
            amount_cents: 100,
            held_cents: 50,
        },
        EscrowError::ArithmeticOverflow,
    ];

    for variant in variants {
        let msg = variant.to_string();
        assert!(!msg.is_empty());
        let err_ref: &dyn Error = &variant;
        assert!(err_ref.source().is_none());
    }
}

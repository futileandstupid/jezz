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
        ledger.principal_cents,
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents
    );
}

#[test]
fn open_escrow_accepts_positive_principal() {
    let ledger = open_escrow(10_000).expect("positive principal should open");
    assert_eq!(ledger.principal_cents, 10_000);
    assert_eq!(ledger.held_cents, 10_000);
    assert_eq!(ledger.released_cents, 0);
    assert_eq!(ledger.refunded_cents, 0);
    assert_eq!(ledger.state, EscrowState::Funded);
    assert!(ledger.applied_event_ids.is_empty());
    assert_conserved(&ledger);
}

#[test]
fn open_escrow_rejects_zero_and_negative_principal() {
    assert_eq!(
        open_escrow(0),
        Err(EscrowError::InvalidPrincipal { principal_cents: 0 })
    );
    assert_eq!(
        open_escrow(-500),
        Err(EscrowError::InvalidPrincipal {
            principal_cents: -500
        })
    );
}

#[test]
fn partial_release_and_refund_then_full_settlement_closes_escrow() {
    let ledger = open_escrow(10_000).expect("open");

    let ledger = apply_escrow_event(&ledger, &evt("evt-1", ActionKind::Release, 4_000))
        .expect("partial release");
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_eq!(ledger.held_cents, 6_000);
    assert_eq!(ledger.released_cents, 4_000);
    assert_eq!(ledger.refunded_cents, 0);
    assert_conserved(&ledger);

    let ledger = apply_escrow_event(&ledger, &evt("evt-2", ActionKind::Refund, 2_000))
        .expect("partial refund");
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_eq!(ledger.held_cents, 4_000);
    assert_eq!(ledger.released_cents, 4_000);
    assert_eq!(ledger.refunded_cents, 2_000);
    assert_conserved(&ledger);

    let ledger = apply_escrow_event(&ledger, &evt("evt-3", ActionKind::Release, 4_000))
        .expect("final release");
    assert_eq!(ledger.state, EscrowState::Closed);
    assert_eq!(ledger.held_cents, 0);
    assert_eq!(ledger.released_cents, 8_000);
    assert_eq!(ledger.refunded_cents, 2_000);
    assert_eq!(ledger.applied_event_ids, vec!["evt-1", "evt-2", "evt-3"]);
    assert_conserved(&ledger);
}

#[test]
fn duplicate_event_id_is_idempotent_across_all_states() {
    let ledger = open_escrow(5_000).expect("open");
    let funded = apply_escrow_event(&ledger, &evt("evt-rel", ActionKind::Release, 1_000))
        .expect("release");
    let replayed_funded = apply_escrow_event(&funded, &evt("evt-rel", ActionKind::Release, 9_999))
        .expect("idempotent replay in Funded");
    assert_eq!(replayed_funded, funded);

    let frozen = apply_escrow_event(&funded, &evt("evt-frz", ActionKind::Freeze, 0))
        .expect("freeze");
    let replayed_frozen = apply_escrow_event(&frozen, &evt("evt-frz", ActionKind::Freeze, 123))
        .expect("idempotent replay in Frozen");
    assert_eq!(replayed_frozen, frozen);

    let unfrozen = apply_escrow_event(&frozen, &evt("evt-unfrz", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    let closed = apply_escrow_event(&unfrozen, &evt("evt-close", ActionKind::Refund, 4_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    let replayed_closed = apply_escrow_event(&closed, &evt("evt-close", ActionKind::Refund, 4_000))
        .expect("idempotent replay in Closed");
    assert_eq!(replayed_closed, closed);
}

#[test]
fn closed_escrow_rejects_new_events() {
    let ledger = open_escrow(1_000).expect("open");
    let closed = apply_escrow_event(&ledger, &evt("evt-1", ActionKind::Release, 1_000))
        .expect("close");
    assert_eq!(closed.state, EscrowState::Closed);

    for action in [
        ActionKind::Release,
        ActionKind::Refund,
        ActionKind::Freeze,
        ActionKind::Unfreeze,
    ] {
        let res = apply_escrow_event(&closed, &evt("evt-new", action, 0));
        assert_eq!(res, Err(EscrowError::EscrowClosed));
    }
}

#[test]
fn freeze_unfreeze_validation_and_frozen_payout_guards() {
    let ledger = open_escrow(5_000).expect("open");

    assert_eq!(
        apply_escrow_event(&ledger, &evt("evt-bad-frz", ActionKind::Freeze, 100)),
        Err(EscrowError::InvalidAmount {
            action: ActionKind::Freeze,
            amount_cents: 100,
            held_cents: 5_000,
        })
    );

    assert_eq!(
        apply_escrow_event(&ledger, &evt("evt-bad-unfrz", ActionKind::Unfreeze, 0)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Funded,
            action: ActionKind::Unfreeze,
        })
    );

    let frozen = apply_escrow_event(&ledger, &evt("evt-frz", ActionKind::Freeze, 0))
        .expect("freeze");
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_conserved(&frozen);

    assert_eq!(
        apply_escrow_event(&frozen, &evt("evt-rel-frz", ActionKind::Release, 1_000)),
        Err(EscrowError::EscrowFrozen)
    );
    assert_eq!(
        apply_escrow_event(&frozen, &evt("evt-ref-frz", ActionKind::Refund, 1_000)),
        Err(EscrowError::EscrowFrozen)
    );
    assert_eq!(
        apply_escrow_event(&frozen, &evt("evt-frz-again", ActionKind::Freeze, 0)),
        Err(EscrowError::InvalidStateTransition {
            state: EscrowState::Frozen,
            action: ActionKind::Freeze,
        })
    );
    assert_eq!(
        apply_escrow_event(&frozen, &evt("evt-unfrz-nonzero", ActionKind::Unfreeze, 50)),
        Err(EscrowError::InvalidAmount {
            action: ActionKind::Unfreeze,
            amount_cents: 50,
            held_cents: 5_000,
        })
    );

    let unfrozen = apply_escrow_event(&frozen, &evt("evt-unfrz", ActionKind::Unfreeze, 0))
        .expect("unfreeze");
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_conserved(&unfrozen);
}

#[test]
fn payout_out_of_bounds_is_rejected() {
    let ledger = open_escrow(5_000).expect("open");

    for action in [ActionKind::Release, ActionKind::Refund] {
        for bad_amount in [-100, 0, 5_001] {
            assert_eq!(
                apply_escrow_event(&ledger, &evt("evt-bad", action, bad_amount)),
                Err(EscrowError::InvalidAmount {
                    action,
                    amount_cents: bad_amount,
                    held_cents: 5_000,
                })
            );
        }
    }
}

#[test]
fn escrow_error_implements_display_and_error() {
    let errors: Vec<EscrowError> = vec![
        EscrowError::InvalidPrincipal { principal_cents: 0 },
        EscrowError::EscrowClosed,
        EscrowError::EscrowFrozen,
        EscrowError::InvalidAmount {
            action: ActionKind::Release,
            amount_cents: 10,
            held_cents: 5,
        },
        EscrowError::InvalidStateTransition {
            state: EscrowState::Funded,
            action: ActionKind::Unfreeze,
        },
    ];

    for err in errors {
        let msg = format!("{err}");
        assert!(!msg.is_empty());
        let std_err: &dyn Error = &err;
        assert!(std_err.source().is_none());
    }
}

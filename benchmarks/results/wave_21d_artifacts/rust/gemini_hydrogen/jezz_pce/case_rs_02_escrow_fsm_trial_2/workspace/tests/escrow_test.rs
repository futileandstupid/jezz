use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowEvent, EscrowLedger, EscrowState,
};

fn dummy_ledger() -> EscrowLedger {
    EscrowLedger {
        principal_cents: 0,
        held_cents: 0,
        released_cents: 0,
        refunded_cents: 0,
        state: EscrowState::Closed,
        applied_event_ids: Vec::new(),
    }
}

fn must_open(principal_cents: i64) -> EscrowLedger {
    match open_escrow(principal_cents) {
        Ok(ledger) => ledger,
        Err(err) => {
            assert!(false, "expected open_escrow to succeed: {:?}", err);
            dummy_ledger()
        }
    }
}

fn must_apply(ledger: &EscrowLedger, event: &EscrowEvent) -> EscrowLedger {
    match apply_escrow_event(ledger, event) {
        Ok(next) => next,
        Err(err) => {
            assert!(false, "expected apply_escrow_event to succeed: {:?}", err);
            dummy_ledger()
        }
    }
}

fn assert_conserves(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-500).is_err());

    let ledger = must_open(10_000);
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_conserves(&ledger);

    assert!(apply_escrow_event(&ledger, &make_event("bad-zero", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&ledger, &make_event("bad-over", ActionKind::Release, 10_001)).is_err());

    let after_rel = must_apply(&ledger, &make_event("evt-1", ActionKind::Release, 4_000));
    assert_eq!(after_rel.held_cents, 6_000);
    assert_eq!(after_rel.released_cents, 4_000);
    assert_eq!(after_rel.state, EscrowState::Funded);
    assert_conserves(&after_rel);

    let frozen = must_apply(&after_rel, &make_event("evt-2", ActionKind::Freeze, 0));
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_conserves(&frozen);

    let unfrozen = must_apply(&frozen, &make_event("evt-3", ActionKind::Unfreeze, 0));
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_conserves(&unfrozen);

    let closed = must_apply(&unfrozen, &make_event("evt-4", ActionKind::Refund, 6_000));
    assert_eq!(closed.held_cents, 0);
    assert_eq!(closed.refunded_cents, 6_000);
    assert_eq!(closed.state, EscrowState::Closed);
    assert_conserves(&closed);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let ledger = must_open(5_000);
    let rel_evt = make_event("evt-rel-1", ActionKind::Release, 2_000);
    let after_rel = must_apply(&ledger, &rel_evt);
    let replayed_rel = must_apply(&after_rel, &rel_evt);
    assert_eq!(replayed_rel, after_rel);

    assert!(apply_escrow_event(&after_rel, &make_event("evt-bad-frz", ActionKind::Freeze, 100)).is_err());

    let frozen = must_apply(&after_rel, &make_event("evt-frz-1", ActionKind::Freeze, 0));
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert!(apply_escrow_event(&frozen, &make_event("evt-frz-rel", ActionKind::Release, 1_000)).is_err());
    assert!(apply_escrow_event(&frozen, &make_event("evt-frz-ref", ActionKind::Refund, 1_000)).is_err());

    let replayed_frozen = must_apply(&frozen, &rel_evt);
    assert_eq!(replayed_frozen, frozen);

    let unfrozen = must_apply(&frozen, &make_event("evt-unfrz-1", ActionKind::Unfreeze, 0));
    let close_evt = make_event("evt-ref-all", ActionKind::Refund, 3_000);
    let closed = must_apply(&unfrozen, &close_evt);
    assert_eq!(closed.state, EscrowState::Closed);
    assert!(apply_escrow_event(&closed, &make_event("evt-closed-rel", ActionKind::Release, 1)).is_err());

    let replayed_closed = must_apply(&closed, &close_evt);
    assert_eq!(replayed_closed, closed);
}

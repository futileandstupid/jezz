use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowEvent, EscrowLedger, EscrowState,
};

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: String::from(event_id),
        action,
        amount_cents,
    }
}

fn assert_conserves_principal(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

fn open_ok(principal_cents: i64) -> EscrowLedger {
    let res = open_escrow(principal_cents);
    assert!(res.is_ok());
    match res {
        Ok(ledger) => ledger,
        Err(_) => EscrowLedger {
            principal_cents,
            held_cents: principal_cents,
            released_cents: 0,
            refunded_cents: 0,
            state: EscrowState::Funded,
            applied_event_ids: Vec::new(),
        },
    }
}

fn apply_ok(ledger: &EscrowLedger, event: &EscrowEvent) -> EscrowLedger {
    let res = apply_escrow_event(ledger, event);
    assert!(res.is_ok());
    match res {
        Ok(next) => next,
        Err(_) => ledger.clone(),
    }
}

fn apply_and_check(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
) -> EscrowLedger {
    let event = make_event(event_id, action, amount_cents);
    let next = apply_ok(ledger, &event);
    assert_conserves_principal(&next);
    next
}

fn assert_rejected(ledger: &EscrowLedger, event_id: &str, action: ActionKind, amount_cents: i64) {
    let event = make_event(event_id, action, amount_cents);
    assert!(apply_escrow_event(ledger, &event).is_err());
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-100).is_err());

    let ledger = open_ok(1000);
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_eq!(ledger.held_cents, 1000);
    assert_conserves_principal(&ledger);

    let ledger = apply_and_check(&ledger, "evt-rel-1", ActionKind::Release, 400);
    assert_eq!(ledger.held_cents, 600);
    assert_eq!(ledger.released_cents, 400);

    assert_rejected(&ledger, "evt-freeze-bad", ActionKind::Freeze, 1);
    let ledger = apply_and_check(&ledger, "evt-freeze", ActionKind::Freeze, 0);
    assert_eq!(ledger.state, EscrowState::Frozen);

    let ledger = apply_and_check(&ledger, "evt-unfreeze", ActionKind::Unfreeze, 0);
    assert_eq!(ledger.state, EscrowState::Funded);

    let ledger = apply_and_check(&ledger, "evt-ref-1", ActionKind::Refund, 250);
    assert_eq!(ledger.held_cents, 350);
    assert_eq!(ledger.refunded_cents, 250);

    assert_rejected(&ledger, "evt-over", ActionKind::Release, 351);
    assert_rejected(&ledger, "evt-zero", ActionKind::Refund, 0);

    let closed = apply_and_check(&ledger, "evt-rel-final", ActionKind::Release, 350);
    assert_eq!(closed.state, EscrowState::Closed);
    assert_eq!(closed.held_cents, 0);
    assert_eq!(closed.released_cents, 750);
    assert_eq!(closed.refunded_cents, 250);

    let second = open_ok(500);
    let second_closed = apply_and_check(&second, "evt-ref-all", ActionKind::Refund, 500);
    assert_eq!(second_closed.state, EscrowState::Closed);
    assert_eq!(second_closed.held_cents, 0);
    assert_eq!(second_closed.refunded_cents, 500);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let ledger = open_ok(500);
    let rel_event = make_event("evt-1", ActionKind::Release, 200);
    let after_rel = apply_ok(&ledger, &rel_event);
    assert_eq!(apply_ok(&after_rel, &rel_event), after_rel);

    let freeze_event = make_event("evt-freeze", ActionKind::Freeze, 0);
    let frozen = apply_ok(&after_rel, &freeze_event);
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(apply_ok(&frozen, &rel_event), frozen);

    assert_rejected(&frozen, "evt-frozen-rel", ActionKind::Release, 100);
    assert_rejected(&frozen, "evt-frozen-ref", ActionKind::Refund, 100);

    let unfrozen = apply_and_check(&frozen, "evt-unfreeze", ActionKind::Unfreeze, 0);
    assert_eq!(unfrozen.state, EscrowState::Funded);
    assert_eq!(apply_ok(&unfrozen, &freeze_event), unfrozen);

    let close_event = make_event("evt-close", ActionKind::Release, 300);
    let closed = apply_ok(&unfrozen, &close_event);
    assert_eq!(closed.state, EscrowState::Closed);
    assert_eq!(apply_ok(&closed, &close_event), closed);

    assert_rejected(&closed, "evt-closed-rel", ActionKind::Release, 1);
    assert_rejected(&closed, "evt-closed-ref", ActionKind::Refund, 1);
    assert_rejected(&closed, "evt-closed-freeze", ActionKind::Freeze, 0);
}

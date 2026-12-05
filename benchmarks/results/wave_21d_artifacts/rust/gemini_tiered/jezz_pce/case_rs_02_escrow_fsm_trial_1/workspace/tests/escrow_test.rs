use escrow_rs::{
    ActionKind, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event, open_escrow,
};

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn assert_ledger_invariants(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(
        ledger.state == EscrowState::Closed,
        ledger.held_cents == 0
    );
}

fn must_open(principal_cents: i64) -> EscrowLedger {
    match open_escrow(principal_cents) {
        Ok(ledger) => {
            assert_ledger_invariants(&ledger);
            ledger
        }
        Err(err) => {
            assert!(false, "open_escrow({principal_cents}) failed: {err:?}");
            EscrowLedger {
                principal_cents: 0,
                held_cents: 0,
                released_cents: 0,
                refunded_cents: 0,
                state: EscrowState::Closed,
                applied_event_ids: Vec::new(),
            }
        }
    }
}

fn apply_and_check(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
) -> EscrowLedger {
    let event = make_event(event_id, action, amount_cents);
    match apply_escrow_event(ledger, &event) {
        Ok(next) => {
            assert_ledger_invariants(&next);
            next
        }
        Err(err) => {
            assert!(false, "event {event_id} failed: {err:?}");
            ledger.clone()
        }
    }
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-50).is_err());

    let l0 = must_open(1_000);
    assert_eq!(l0.state, EscrowState::Funded);

    let l1 = apply_and_check(&l0, "e1", ActionKind::Release, 400);
    assert_eq!(l1.held_cents, 600);
    assert_eq!(l1.released_cents, 400);

    let l2 = apply_and_check(&l1, "e2", ActionKind::Freeze, 0);
    assert_eq!(l2.state, EscrowState::Frozen);

    let l3 = apply_and_check(&l2, "e3", ActionKind::Unfreeze, 0);
    assert_eq!(l3.state, EscrowState::Funded);

    let l4 = apply_and_check(&l3, "e4", ActionKind::Refund, 250);
    assert_eq!(l4.held_cents, 350);
    assert_eq!(l4.refunded_cents, 250);

    let l5 = apply_and_check(&l4, "e5", ActionKind::Release, 350);
    assert_eq!(l5.held_cents, 0);
    assert_eq!(l5.state, EscrowState::Closed);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let l0 = must_open(500);
    let evt1 = make_event("evt-1", ActionKind::Release, 200);
    let l1 = apply_and_check(&l0, "evt-1", ActionKind::Release, 200);
    assert_eq!(apply_escrow_event(&l1, &evt1), Ok(l1.clone()));

    let l2 = apply_and_check(&l1, "evt-2", ActionKind::Freeze, 0);
    assert_eq!(apply_escrow_event(&l2, &evt1), Ok(l2.clone()));
    assert!(apply_escrow_event(&l2, &make_event("evt-3", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-4", ActionKind::Refund, 100)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-5", ActionKind::Freeze, 10)).is_err());

    let l3 = apply_and_check(&l2, "evt-6", ActionKind::Unfreeze, 0);
    assert!(apply_escrow_event(&l3, &make_event("evt-7", ActionKind::Release, 301)).is_err());
    assert!(apply_escrow_event(&l3, &make_event("evt-8", ActionKind::Release, 0)).is_err());

    let evt9 = make_event("evt-9", ActionKind::Refund, 300);
    let l4 = apply_and_check(&l3, "evt-9", ActionKind::Refund, 300);
    assert_eq!(l4.state, EscrowState::Closed);
    assert_eq!(apply_escrow_event(&l4, &evt9), Ok(l4.clone()));
    assert!(apply_escrow_event(&l4, &make_event("evt-10", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-11", ActionKind::Freeze, 0)).is_err());
}

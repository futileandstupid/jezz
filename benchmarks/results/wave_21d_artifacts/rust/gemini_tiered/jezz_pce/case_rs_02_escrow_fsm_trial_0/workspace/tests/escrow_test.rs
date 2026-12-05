use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowEvent, EscrowLedger, EscrowState,
};

fn assert_invariants(ledger: &EscrowLedger) {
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

fn open_ok(principal_cents: i64) -> Option<EscrowLedger> {
    let res = open_escrow(principal_cents);
    assert!(res.is_ok());
    match res {
        Ok(ledger) => {
            assert_invariants(&ledger);
            Some(ledger)
        }
        Err(_) => None,
    }
}

fn step_ok(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
) -> Option<EscrowLedger> {
    let res = apply_escrow_event(ledger, &make_event(event_id, action, amount_cents));
    assert!(res.is_ok());
    match res {
        Ok(next) => {
            assert_invariants(&next);
            Some(next)
        }
        Err(_) => None,
    }
}

fn assert_rejected_controls_and_payouts(ledger: &EscrowLedger) {
    assert!(apply_escrow_event(ledger, &make_event("bad-zero", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(ledger, &make_event("bad-neg", ActionKind::Refund, -10)).is_err());
    assert!(apply_escrow_event(
        ledger,
        &make_event("bad-over", ActionKind::Release, ledger.held_cents + 1)
    )
    .is_err());
    assert!(apply_escrow_event(ledger, &make_event("bad-frz", ActionKind::Freeze, 1)).is_err());
    assert!(
        apply_escrow_event(ledger, &make_event("bad-unfrz", ActionKind::Unfreeze, 1)).is_err()
    );
}

fn assert_closed_rejects_new_events(closed: &EscrowLedger) {
    assert!(apply_escrow_event(closed, &make_event("c-rel", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(closed, &make_event("c-ref", ActionKind::Refund, 1)).is_err());
    assert!(apply_escrow_event(closed, &make_event("c-frz", ActionKind::Freeze, 0)).is_err());
    assert!(apply_escrow_event(closed, &make_event("c-unfrz", ActionKind::Unfreeze, 0)).is_err());
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-500).is_err());

    let Some(ledger) = open_ok(10_000) else { return };
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_eq!(ledger.held_cents, 10_000);

    let Some(ledger) = step_ok(&ledger, "e1", ActionKind::Release, 3_500) else { return };
    assert_eq!(ledger.released_cents, 3_500);
    assert_eq!(ledger.held_cents, 6_500);
    assert_rejected_controls_and_payouts(&ledger);

    let Some(ledger) = step_ok(&ledger, "e2", ActionKind::Freeze, 0) else { return };
    assert_eq!(ledger.state, EscrowState::Frozen);

    let Some(ledger) = step_ok(&ledger, "e3", ActionKind::Unfreeze, 0) else { return };
    assert_eq!(ledger.state, EscrowState::Funded);

    let Some(ledger) = step_ok(&ledger, "e4", ActionKind::Refund, 2_500) else { return };
    assert_eq!(ledger.refunded_cents, 2_500);
    assert_eq!(ledger.held_cents, 4_000);

    let Some(ledger) = step_ok(&ledger, "e5", ActionKind::Release, 4_000) else { return };
    assert_eq!(ledger.held_cents, 0);
    assert_eq!(ledger.released_cents, 7_500);
    assert_eq!(ledger.refunded_cents, 2_500);
    assert_eq!(ledger.state, EscrowState::Closed);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let Some(ledger) = open_ok(5_000) else { return };
    let evt1 = make_event("evt-1", ActionKind::Release, 1_500);
    let Some(after_1) = step_ok(&ledger, "evt-1", ActionKind::Release, 1_500) else { return };
    assert_eq!(apply_escrow_event(&after_1, &evt1), Ok(after_1.clone()));

    let evt2 = make_event("evt-2", ActionKind::Freeze, 0);
    let Some(frozen) = step_ok(&after_1, "evt-2", ActionKind::Freeze, 0) else { return };
    assert_eq!(frozen.state, EscrowState::Frozen);
    assert_eq!(apply_escrow_event(&frozen, &evt2), Ok(frozen.clone()));
    assert_eq!(apply_escrow_event(&frozen, &evt1), Ok(frozen.clone()));
    assert!(apply_escrow_event(&frozen, &make_event("evt-3", ActionKind::Release, 1_000)).is_err());
    assert!(apply_escrow_event(&frozen, &make_event("evt-4", ActionKind::Refund, 1_000)).is_err());

    let Some(unfrozen) = step_ok(&frozen, "evt-5", ActionKind::Unfreeze, 0) else { return };
    assert_eq!(unfrozen.state, EscrowState::Funded);

    let evt6 = make_event("evt-6", ActionKind::Refund, 3_500);
    let Some(closed) = step_ok(&unfrozen, "evt-6", ActionKind::Refund, 3_500) else { return };
    assert_eq!(closed.state, EscrowState::Closed);
    assert_eq!(apply_escrow_event(&closed, &evt6), Ok(closed.clone()));
    assert_eq!(apply_escrow_event(&closed, &evt1), Ok(closed.clone()));
    assert_closed_rejects_new_events(&closed);
}

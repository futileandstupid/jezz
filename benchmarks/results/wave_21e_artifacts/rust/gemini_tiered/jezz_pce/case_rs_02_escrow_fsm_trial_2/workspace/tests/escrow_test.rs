use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowEvent, EscrowLedger, EscrowState,
};

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn assert_conserves(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

fn apply_step(ledger: &mut EscrowLedger, event: &EscrowEvent) {
    let res = apply_escrow_event(ledger, event);
    assert!(res.is_ok());
    if let Ok(next) = res {
        *ledger = next;
    }
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-100).is_err());

    let opened = open_escrow(1000);
    assert!(opened.is_ok());
    let Ok(mut ledger) = opened else {
        return;
    };
    assert_conserves(&ledger);
    assert_eq!(ledger.state, EscrowState::Funded);

    apply_step(&mut ledger, &make_event("ev-rel-1", ActionKind::Release, 400));
    assert_conserves(&ledger);
    assert_eq!(ledger.released_cents, 400);
    assert_eq!(ledger.held_cents, 600);

    apply_step(&mut ledger, &make_event("ev-ref-1", ActionKind::Refund, 250));
    assert_conserves(&ledger);
    assert_eq!(ledger.refunded_cents, 250);
    assert_eq!(ledger.held_cents, 350);

    assert!(apply_escrow_event(&ledger, &make_event("ev-bad-over", ActionKind::Release, 351)).is_err());
    assert!(apply_escrow_event(&ledger, &make_event("ev-bad-zero", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&ledger, &make_event("ev-bad-neg", ActionKind::Refund, -1)).is_err());
    assert!(apply_escrow_event(&ledger, &make_event("ev-bad-frz", ActionKind::Freeze, 10)).is_err());

    apply_step(&mut ledger, &make_event("ev-frz-1", ActionKind::Freeze, 0));
    assert_conserves(&ledger);
    assert_eq!(ledger.state, EscrowState::Frozen);

    apply_step(&mut ledger, &make_event("ev-unfrz-1", ActionKind::Unfreeze, 0));
    assert_conserves(&ledger);
    assert_eq!(ledger.state, EscrowState::Funded);

    apply_step(&mut ledger, &make_event("ev-ref-2", ActionKind::Refund, 350));
    assert_conserves(&ledger);
    assert_eq!(ledger.state, EscrowState::Closed);
    assert_eq!(ledger.held_cents, 0);

    assert!(apply_escrow_event(&ledger, &make_event("ev-after-close", ActionKind::Release, 1)).is_err());
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let opened = open_escrow(500);
    assert!(opened.is_ok());
    let Ok(mut ledger) = opened else {
        return;
    };

    let ev_rel = make_event("ev-1", ActionKind::Release, 200);
    apply_step(&mut ledger, &ev_rel);
    assert_conserves(&ledger);
    assert_eq!(apply_escrow_event(&ledger, &ev_rel), Ok(ledger.clone()));

    let ev_frz = make_event("ev-2", ActionKind::Freeze, 0);
    apply_step(&mut ledger, &ev_frz);
    assert_eq!(ledger.state, EscrowState::Frozen);
    assert_eq!(apply_escrow_event(&ledger, &ev_frz), Ok(ledger.clone()));
    assert_eq!(apply_escrow_event(&ledger, &ev_rel), Ok(ledger.clone()));

    assert!(apply_escrow_event(&ledger, &make_event("ev-3", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&ledger, &make_event("ev-4", ActionKind::Refund, 100)).is_err());

    apply_step(&mut ledger, &make_event("ev-5", ActionKind::Unfreeze, 0));
    assert_eq!(ledger.state, EscrowState::Funded);

    let ev_drain = make_event("ev-6", ActionKind::Release, 300);
    apply_step(&mut ledger, &ev_drain);
    assert_conserves(&ledger);
    assert_eq!(ledger.state, EscrowState::Closed);

    assert_eq!(apply_escrow_event(&ledger, &ev_drain), Ok(ledger.clone()));
    assert_eq!(apply_escrow_event(&ledger, &ev_rel), Ok(ledger.clone()));
    assert!(apply_escrow_event(&ledger, &make_event("ev-7", ActionKind::Freeze, 0)).is_err());
    assert!(apply_escrow_event(&ledger, &make_event("ev-8", ActionKind::Release, 1)).is_err());
}

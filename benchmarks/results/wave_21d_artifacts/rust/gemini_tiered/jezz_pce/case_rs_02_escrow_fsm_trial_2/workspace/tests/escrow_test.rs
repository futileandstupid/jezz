use escrow_rs::{
    ActionKind, EscrowError, EscrowEvent, EscrowLedger, EscrowState, apply_escrow_event,
    open_escrow,
};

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

fn apply_ok(ledger: &EscrowLedger, event: &EscrowEvent) -> EscrowLedger {
    let result = apply_escrow_event(ledger, event);
    assert!(result.is_ok());
    match result {
        Ok(next) => next,
        Err(_) => ledger.clone(),
    }
}

#[test]
fn test_escrow_conserves_principal() {
    assert_eq!(open_escrow(0), Err(EscrowError::NonPositivePrincipal(0)));
    assert_eq!(
        open_escrow(-50),
        Err(EscrowError::NonPositivePrincipal(-50))
    );

    let opened = open_escrow(1000);
    assert!(opened.is_ok());
    let l0 = match opened {
        Ok(ledger) => ledger,
        Err(_) => return,
    };
    assert_eq!(l0.state, EscrowState::Funded);
    assert_eq!(l0.held_cents, 1000);
    assert_conserves(&l0);

    let l1 = apply_ok(&l0, &make_event("e1", ActionKind::Release, 400));
    assert_eq!(l1.held_cents, 600);
    assert_eq!(l1.released_cents, 400);
    assert_eq!(l1.state, EscrowState::Funded);
    assert_conserves(&l1);

    assert!(apply_escrow_event(&l1, &make_event("bad-zero", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&l1, &make_event("bad-over", ActionKind::Refund, 601)).is_err());

    let l2 = apply_ok(&l1, &make_event("e2", ActionKind::Freeze, 0));
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_conserves(&l2);

    let l3 = apply_ok(&l2, &make_event("e3", ActionKind::Unfreeze, 0));
    assert_eq!(l3.state, EscrowState::Funded);
    assert_conserves(&l3);

    let l4 = apply_ok(&l3, &make_event("e4", ActionKind::Refund, 600));
    assert_eq!(l4.held_cents, 0);
    assert_eq!(l4.refunded_cents, 600);
    assert_eq!(l4.state, EscrowState::Closed);
    assert_conserves(&l4);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let opened = open_escrow(500);
    assert!(opened.is_ok());
    let l0 = match opened {
        Ok(ledger) => ledger,
        Err(_) => return,
    };

    let evt1 = make_event("evt-1", ActionKind::Release, 200);
    let l1 = apply_ok(&l0, &evt1);
    let replayed_funded = apply_ok(&l1, &evt1);
    assert_eq!(replayed_funded, l1);

    assert!(apply_escrow_event(&l1, &make_event("bad-ctrl", ActionKind::Freeze, 10)).is_err());

    let l2 = apply_ok(&l1, &make_event("evt-2", ActionKind::Freeze, 0));
    assert_eq!(l2.state, EscrowState::Frozen);
    assert_eq!(apply_ok(&l2, &evt1), l2);

    assert!(apply_escrow_event(&l2, &make_event("evt-3", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&l2, &make_event("evt-4", ActionKind::Refund, 100)).is_err());

    let l3 = apply_ok(&l2, &make_event("evt-5", ActionKind::Unfreeze, 0));
    let l4 = apply_ok(&l3, &make_event("evt-6", ActionKind::Refund, 300));
    assert_eq!(l4.state, EscrowState::Closed);
    assert_eq!(apply_ok(&l4, &evt1), l4);

    assert!(apply_escrow_event(&l4, &make_event("evt-7", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&l4, &make_event("evt-8", ActionKind::Freeze, 0)).is_err());
}

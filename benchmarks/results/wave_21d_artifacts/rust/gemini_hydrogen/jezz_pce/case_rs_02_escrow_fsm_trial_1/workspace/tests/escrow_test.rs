use escrow_rs::{
    apply_escrow_event, open_escrow, ActionKind, EscrowError, EscrowEvent, EscrowLedger,
    EscrowState,
};

fn assert_conserves_invariant(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(
        ledger.state == EscrowState::Closed,
        ledger.held_cents == 0
    );
}

fn make_event(event_id: &str, action: ActionKind, amount_cents: i64) -> EscrowEvent {
    EscrowEvent {
        event_id: event_id.to_string(),
        action,
        amount_cents,
    }
}

fn apply_and_check(
    ledger: &EscrowLedger,
    event_id: &str,
    action: ActionKind,
    amount_cents: i64,
) -> Result<EscrowLedger, EscrowError> {
    let next = apply_escrow_event(ledger, &make_event(event_id, action, amount_cents))?;
    assert_conserves_invariant(&next);
    Ok(next)
}

fn assert_invalid_funded_events(ledger: &EscrowLedger) {
    assert!(apply_escrow_event(ledger, &make_event("bad-zero", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(ledger, &make_event("bad-neg", ActionKind::Refund, -10)).is_err());
    assert!(apply_escrow_event(ledger, &make_event("bad-over", ActionKind::Release, 1001)).is_err());
    assert!(apply_escrow_event(ledger, &make_event("bad-freeze", ActionKind::Freeze, 1)).is_err());
}

#[test]
fn test_escrow_conserves_principal() -> Result<(), EscrowError> {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-500).is_err());

    let ledger = open_escrow(1000)?;
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_conserves_invariant(&ledger);
    assert_invalid_funded_events(&ledger);

    let ledger = apply_and_check(&ledger, "rel-1", ActionKind::Release, 400)?;
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_eq!(ledger.held_cents, 600);

    let ledger = apply_and_check(&ledger, "ref-1", ActionKind::Refund, 250)?;
    assert_eq!(ledger.state, EscrowState::Funded);
    assert_eq!(ledger.held_cents, 350);

    let ledger = apply_and_check(&ledger, "frz-1", ActionKind::Freeze, 0)?;
    assert_eq!(ledger.state, EscrowState::Frozen);
    assert!(apply_escrow_event(&ledger, &make_event("bad-unfrz", ActionKind::Unfreeze, 5)).is_err());

    let ledger = apply_and_check(&ledger, "unfrz-1", ActionKind::Unfreeze, 0)?;
    assert_eq!(ledger.state, EscrowState::Funded);

    let ledger = apply_and_check(&ledger, "rel-2", ActionKind::Release, 350)?;
    assert_eq!(ledger.state, EscrowState::Closed);
    assert_eq!(ledger.held_cents, 0);
    assert_eq!(ledger.released_cents, 750);
    assert_eq!(ledger.refunded_cents, 250);

    Ok(())
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() -> Result<(), EscrowError> {
    let ledger = open_escrow(1000)?;
    let evt1 = make_event("evt-1", ActionKind::Release, 300);
    let ledger = apply_escrow_event(&ledger, &evt1)?;
    assert_eq!(ledger.held_cents, 700);

    let replayed_funded = apply_escrow_event(&ledger, &evt1)?;
    assert_eq!(replayed_funded, ledger);

    let evt2 = make_event("evt-2", ActionKind::Freeze, 0);
    let frozen = apply_escrow_event(&ledger, &evt2)?;
    assert_eq!(frozen.state, EscrowState::Frozen);

    assert_eq!(apply_escrow_event(&frozen, &evt1)?, frozen);
    assert_eq!(apply_escrow_event(&frozen, &evt2)?, frozen);

    assert!(apply_escrow_event(&frozen, &make_event("evt-rel-frozen", ActionKind::Release, 100)).is_err());
    assert!(apply_escrow_event(&frozen, &make_event("evt-ref-frozen", ActionKind::Refund, 100)).is_err());

    let evt3 = make_event("evt-3", ActionKind::Unfreeze, 0);
    let unfrozen = apply_escrow_event(&frozen, &evt3)?;
    assert_eq!(unfrozen.state, EscrowState::Funded);

    let evt4 = make_event("evt-4", ActionKind::Refund, 700);
    let closed = apply_escrow_event(&unfrozen, &evt4)?;
    assert_eq!(closed.state, EscrowState::Closed);
    assert_eq!(closed.held_cents, 0);

    assert_eq!(apply_escrow_event(&closed, &evt1)?, closed);
    assert_eq!(apply_escrow_event(&closed, &evt4)?, closed);

    assert!(apply_escrow_event(&closed, &make_event("evt-5", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&closed, &make_event("evt-6", ActionKind::Refund, 1)).is_err());
    assert!(apply_escrow_event(&closed, &make_event("evt-7", ActionKind::Freeze, 0)).is_err());
    assert!(apply_escrow_event(&closed, &make_event("evt-8", ActionKind::Unfreeze, 0)).is_err());

    Ok(())
}

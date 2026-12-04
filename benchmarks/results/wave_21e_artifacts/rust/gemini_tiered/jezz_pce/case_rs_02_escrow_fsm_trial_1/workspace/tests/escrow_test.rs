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

fn assert_conserves_principal(ledger: &EscrowLedger) {
    assert_eq!(
        ledger.held_cents + ledger.released_cents + ledger.refunded_cents,
        ledger.principal_cents
    );
    assert_eq!(ledger.state == EscrowState::Closed, ledger.held_cents == 0);
}

fn must_open(principal_cents: i64) -> EscrowLedger {
    match open_escrow(principal_cents) {
        Ok(ledger) => ledger,
        Err(err) => {
            assert_eq!(format!("{:?}", err), "expected Ok from open_escrow");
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

fn must_apply(ledger: &EscrowLedger, event: &EscrowEvent) -> EscrowLedger {
    match apply_escrow_event(ledger, event) {
        Ok(next) => next,
        Err(err) => {
            assert_eq!(format!("{:?}", err), "expected Ok from apply_escrow_event");
            ledger.clone()
        }
    }
}

#[test]
fn test_escrow_conserves_principal() {
    assert!(open_escrow(0).is_err());
    assert!(open_escrow(-500).is_err());

    let s0 = must_open(10_000);
    assert_eq!(s0.state, EscrowState::Funded);
    assert_eq!(s0.held_cents, 10_000);
    assert_conserves_principal(&s0);

    let s1 = must_apply(&s0, &make_event("rel-1", ActionKind::Release, 3_500));
    assert_eq!(s1.held_cents, 6_500);
    assert_eq!(s1.released_cents, 3_500);
    assert_eq!(s1.state, EscrowState::Funded);
    assert_conserves_principal(&s1);

    assert!(apply_escrow_event(&s1, &make_event("bad-ctl", ActionKind::Freeze, 1)).is_err());
    assert!(apply_escrow_event(&s1, &make_event("bad-zero", ActionKind::Release, 0)).is_err());
    assert!(apply_escrow_event(&s1, &make_event("bad-over", ActionKind::Refund, 6_501)).is_err());

    let s2 = must_apply(&s1, &make_event("frz-1", ActionKind::Freeze, 0));
    assert_eq!(s2.state, EscrowState::Frozen);
    assert_conserves_principal(&s2);

    let s3 = must_apply(&s2, &make_event("unfrz-1", ActionKind::Unfreeze, 0));
    assert_eq!(s3.state, EscrowState::Funded);
    assert_conserves_principal(&s3);

    let s4 = must_apply(&s3, &make_event("ref-1", ActionKind::Refund, 2_500));
    assert_eq!(s4.held_cents, 4_000);
    assert_eq!(s4.refunded_cents, 2_500);
    assert_eq!(s4.state, EscrowState::Funded);
    assert_conserves_principal(&s4);

    let s5 = must_apply(&s4, &make_event("rel-2", ActionKind::Release, 4_000));
    assert_eq!(s5.held_cents, 0);
    assert_eq!(s5.released_cents, 7_500);
    assert_eq!(s5.refunded_cents, 2_500);
    assert_eq!(s5.state, EscrowState::Closed);
    assert_conserves_principal(&s5);

    let f0 = must_open(5_000);
    let f1 = must_apply(&f0, &make_event("ref-all", ActionKind::Refund, 5_000));
    assert_eq!(f1.state, EscrowState::Closed);
    assert_conserves_principal(&f1);
}

#[test]
fn test_escrow_idempotency_and_frozen_guard() {
    let s0 = must_open(5_000);
    let e1 = make_event("evt-1", ActionKind::Release, 2_000);
    let s1 = must_apply(&s0, &e1);
    assert_eq!(s1.held_cents, 3_000);
    assert_eq!(s1.released_cents, 2_000);

    let replay_funded = must_apply(&s1, &e1);
    assert_eq!(replay_funded, s1);

    let e2 = make_event("evt-2", ActionKind::Freeze, 0);
    let s2 = must_apply(&s1, &e2);
    assert_eq!(s2.state, EscrowState::Frozen);

    assert_eq!(must_apply(&s2, &e1), s2);
    assert_eq!(must_apply(&s2, &e2), s2);

    assert!(apply_escrow_event(&s2, &make_event("evt-3", ActionKind::Release, 1_000)).is_err());
    assert!(apply_escrow_event(&s2, &make_event("evt-4", ActionKind::Refund, 1_000)).is_err());

    let s3 = must_apply(&s2, &make_event("evt-5", ActionKind::Unfreeze, 0));
    assert_eq!(s3.state, EscrowState::Funded);

    let e6 = make_event("evt-6", ActionKind::Refund, 3_000);
    let s4 = must_apply(&s3, &e6);
    assert_eq!(s4.state, EscrowState::Closed);
    assert_eq!(s4.held_cents, 0);

    assert_eq!(must_apply(&s4, &e1), s4);
    assert_eq!(must_apply(&s4, &e6), s4);

    assert!(apply_escrow_event(&s4, &make_event("evt-7", ActionKind::Release, 1)).is_err());
    assert!(apply_escrow_event(&s4, &make_event("evt-8", ActionKind::Refund, 1)).is_err());
    assert!(apply_escrow_event(&s4, &make_event("evt-9", ActionKind::Freeze, 0)).is_err());
}

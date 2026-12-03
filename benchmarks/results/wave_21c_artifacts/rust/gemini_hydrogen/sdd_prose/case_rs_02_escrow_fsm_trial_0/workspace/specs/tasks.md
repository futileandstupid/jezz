# Tasks: `escrow_rs`

## 1. Crate Setup & Domain Types

- [x] 1.1 Create `Cargo.toml` for `escrow_rs` targeting Rust 2024 edition (`edition = "2024"`) with zero external runtime dependencies.
- [x] 1.2 Define `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` in `src/lib.rs` with the exact field names, types, and `#[derive(...)]` attributes specified in `spec.md` and `design.md`.
- [x] 1.3 Define `EscrowError` (`InvalidPrincipal`, `ClosedState`, `FrozenState`, `InvalidStateTransition`, `InvalidAmount`) in `src/lib.rs` and implement `std::fmt::Display` and `std::error::Error`.

## 2. Core Ledger & State-Transition Implementation

- [x] 2.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs`, returning `Err(EscrowError::InvalidPrincipal)` when `principal_cents <= 0` and initializing `Funded` state with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, and empty `applied_event_ids` (`REQ-1`).
- [x] 2.2 Implement the idempotency check and closed-state guard at the start of `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`, returning `Ok(ledger.clone())` for duplicate `event_id` in any state (`REQ-2`) and `Err(EscrowError::ClosedState)` for non-duplicate events when `ledger.state == EscrowState::Closed` (`REQ-3`).
- [x] 2.3 Implement control-event handling (`ActionKind::Freeze`, `ActionKind::Unfreeze`) in `src/lib.rs`, rejecting `amount_cents != 0` with `EscrowError::InvalidAmount` (`REQ-4`), transitioning `Funded <-> Frozen` on valid events, and returning `Err(EscrowError::InvalidStateTransition)` for `Freeze` on `Frozen` or `Unfreeze` on `Funded` (`REQ-5`).
- [x] 2.4 Implement shared internal helper `apply_payout(ledger, event)` for `ActionKind::Release` and `ActionKind::Refund`, rejecting `Frozen` state with `EscrowError::FrozenState`, enforcing `1 <= event.amount_cents <= ledger.held_cents` (`REQ-6`), using `checked_sub`/`checked_add` to conserve `held_cents + released_cents + refunded_cents == principal_cents`, appending `event.event_id`, and transitioning to `EscrowState::Closed` if and only if `held_cents == 0` (`REQ-7`).
- [x] 2.5 Audit `src/lib.rs` to ensure zero `unwrap()`, `expect()`, `panic!()`, or floating-point arithmetic (`f32`/`f64`) are used (`REQ-8`).

## 3. Integration Tests & Verification

- [x] 3.1 Create `tests/escrow_test.rs` with tests for `open_escrow` accepting positive principals and rejecting `0` and negative values with `EscrowError::InvalidPrincipal` (`REQ-1`).
- [x] 3.2 Add tests in `tests/escrow_test.rs` for partial `Release` and full `Refund` sequences verifying exact cent conservation, `applied_event_ids` ordering, and automatic transition to `EscrowState::Closed` when `held_cents` reaches `0` (`REQ-6`, `REQ-7`).
- [x] 3.3 Add tests in `tests/escrow_test.rs` for idempotent `event_id` replay across `Funded`, `Frozen`, and `Closed` states (`REQ-2`), and rejection of new events on `Closed` ledgers with `EscrowError::ClosedState` (`REQ-3`).
- [x] 3.4 Add tests in `tests/escrow_test.rs` for `Freeze` and `Unfreeze` transitions, blocking `Release`/`Refund` while `Frozen` (`EscrowError::FrozenState`), rejecting `Freeze` on `Frozen` and `Unfreeze` on `Funded` (`EscrowError::InvalidStateTransition`), and rejecting non-zero control event amounts (`EscrowError::InvalidAmount`) (`REQ-4`, `REQ-5`).
- [x] 3.5 Add tests in `tests/escrow_test.rs` for out-of-bounds payout amounts (`0`, negative, and `> held_cents`) returning `Err(EscrowError::InvalidAmount)` (`REQ-6`).
- [x] 3.6 Run `cargo test` and verify all integration tests in `tests/escrow_test.rs` pass cleanly.

# Tasks: `escrow_rs` Crate

## 1. Project Setup & Domain Types
- [x] 1.1 Create or verify `Cargo.toml` with `name = "escrow_rs"`, `edition = "2024"`, and zero external runtime dependencies.
- [x] 1.2 Define `EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, and `EscrowError` in `src/lib.rs` matching the exact public API signatures and derive macros (`Debug`, `Clone`, `Copy` where specified, `PartialEq`, `Eq`).
- [x] 1.3 Implement `std::fmt::Display` and `std::error::Error` for `EscrowError` in `src/lib.rs` covering all five error variants.

## 2. Escrow State Machine Implementation
- [x] 2.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs`, rejecting `principal_cents <= 0` with `EscrowError::InvalidPrincipal { principal_cents }` and initializing `Funded` state with `held_cents == principal_cents`, zero released/refunded cents, and empty `applied_event_ids`.
- [x] 2.2 Implement idempotency check and closed-state guard at the start of `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs` (returning `Ok(ledger.clone())` for duplicate `event_id` in any state, and `Err(EscrowError::EscrowClosed)` for new `event_id` when `ledger.state == EscrowState::Closed`).
- [x] 2.3 Implement `ActionKind::Freeze` and `ActionKind::Unfreeze` handling in `apply_escrow_event`, enforcing `amount_cents == 0` (`EscrowError::InvalidAmount`), valid transitions (`Funded -> Frozen`, `Frozen -> Funded`), invalid transition errors (`EscrowError::InvalidStateTransition`), and appending `event_id` to `applied_event_ids`.
- [x] 2.4 Implement `ActionKind::Release` and `ActionKind::Refund` handling in `apply_escrow_event`, rejecting `Frozen` ledgers (`EscrowError::EscrowFrozen`), enforcing `1 <= amount_cents <= ledger.held_cents` (`EscrowError::InvalidAmount`), updating balances with `checked_sub` and `checked_add`, transitioning to `EscrowState::Closed` when `held_cents == 0`, and appending `event_id` to `applied_event_ids`.
- [x] 2.5 Audit `src/lib.rs` to ensure zero uses of `unwrap()`, `expect()`, `panic!`, or floating-point arithmetic, and strict conservation of `principal_cents == held_cents + released_cents + refunded_cents`.

## 3. Integration Tests & Verification
- [x] 3.1 Create `tests/escrow_test.rs` with tests for `open_escrow` (valid positive principal, `0`, and negative principals).
- [x] 3.2 Add tests in `tests/escrow_test.rs` for partial and full `Release` and `Refund` sequences verifying cent conservation and automatic transition to `EscrowState::Closed` when `held_cents` reaches `0`.
- [x] 3.3 Add tests in `tests/escrow_test.rs` for idempotent `event_id` replay in `Funded`, `Frozen`, and `Closed` states, and for `EscrowError::EscrowClosed` on new events when `Closed`.
- [x] 3.4 Add tests in `tests/escrow_test.rs` for `Freeze`/`Unfreeze` zero-amount validation, `InvalidStateTransition` (`Freeze` while `Frozen`, `Unfreeze` while `Funded`), `EscrowFrozen` on `Release`/`Refund` while `Frozen`, payout bounds (`amount_cents <= 0` and `amount_cents > held_cents`), and `Display`/`Error` trait implementations on `EscrowError`.
- [x] 3.5 Run `cargo test` and verify all tests in `tests/escrow_test.rs` pass with no warnings or panics.

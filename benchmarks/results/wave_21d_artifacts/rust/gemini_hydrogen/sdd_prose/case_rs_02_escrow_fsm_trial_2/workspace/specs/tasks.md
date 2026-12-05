# Tasks: `escrow_rs`

## 1. Crate & Project Setup
- [ ] 1.1 Create `Cargo.toml` configuring package `name = "escrow_rs"` with `edition = "2024"` and zero external dependencies.
- [ ] 1.2 Create the `src/lib.rs` and `tests/escrow_test.rs` module layout.

## 2. Domain Model & Error Types (`src/lib.rs`)
- [ ] 2.1 Define `EscrowState` (`Funded`, `Frozen`, `Closed`) and `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`) with `#[derive(Debug, Clone, Copy, PartialEq, Eq)]`.
- [ ] 2.2 Define `EscrowEvent` (`event_id: String`, `action: ActionKind`, `amount_cents: i64`) and `EscrowLedger` (`principal_cents: i64`, `held_cents: i64`, `released_cents: i64`, `refunded_cents: i64`, `state: EscrowState`, `applied_event_ids: Vec<String>`) with `#[derive(Debug, Clone, PartialEq, Eq)]`.
- [ ] 2.3 Define `EscrowError` (`InvalidPrincipal { principal_cents: i64 }`, `ClosedLedger`, `InvalidStateForAction { state: EscrowState, action: ActionKind }`, `InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 }`) with `#[derive(Debug, Clone, PartialEq, Eq)]`.
- [ ] 2.4 Implement `std::fmt::Display` and `std::error::Error` for `EscrowError`.

## 3. Core Escrow Functions (`src/lib.rs`)
- [ ] 3.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` validating `principal_cents > 0` (REQ-01) and initializing a `Funded` ledger with `held_cents == principal_cents`, zero released/refunded cents, and empty `applied_event_ids` (REQ-02).
- [ ] 3.2 Implement idempotency check in `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` returning `Ok(ledger.clone())` when `event.event_id` is already in `ledger.applied_event_ids` across `Funded`, `Frozen`, and `Closed` states (REQ-03).
- [ ] 3.3 Implement terminal closed-state guard in `apply_escrow_event` returning `Err(EscrowError::ClosedLedger)` for non-duplicate events when `ledger.state == EscrowState::Closed` (REQ-04).
- [ ] 3.4 Implement `ActionKind::Freeze` and `ActionKind::Unfreeze` handling enforcing `event.amount_cents == 0` (REQ-05) and valid state transitions `Funded -> Frozen` (REQ-06) and `Frozen -> Funded` (REQ-07), returning `InvalidStateForAction` otherwise.
- [ ] 3.5 Implement shared payout helper `apply_payout(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` for `ActionKind::Release` and `ActionKind::Refund`, enforcing `Funded` state (REQ-08), `1 <= event.amount_cents <= ledger.held_cents` (REQ-09), exact `i64` arithmetic, auto-transition to `EscrowState::Closed` iff `held_cents == 0` (REQ-10, REQ-11), and strict conservation `principal_cents == held_cents + released_cents + refunded_cents` (REQ-12).
- [ ] 3.6 Audit `src/lib.rs` to ensure zero `unwrap()`, `expect()`, `panic!()`, or floating-point operations are present (REQ-12).

## 4. Integration Tests (`tests/escrow_test.rs`)
- [ ] 4.1 Add `#[test]` cases for `open_escrow` covering valid positive principals (REQ-02) and rejection of `0` and negative principals with `EscrowError::InvalidPrincipal` (REQ-01).
- [ ] 4.2 Add `#[test]` cases for idempotent duplicate `event_id` handling in `Funded`, `Frozen`, and `Closed` states (REQ-03).
- [ ] 4.3 Add `#[test]` cases verifying `Closed` ledgers reject new events across all `ActionKind` variants with `EscrowError::ClosedLedger` (REQ-04).
- [ ] 4.4 Add `#[test]` cases for `Freeze` and `Unfreeze` verifying zero-amount enforcement (REQ-05), valid transitions (REQ-06, REQ-07), and `InvalidStateForAction` on invalid states.
- [ ] 4.5 Add `#[test]` cases for `Release` and `Refund` verifying `Frozen` state rejection (REQ-08), amount bounds (`0`, negative, `> held_cents`) rejection (REQ-09), partial payouts keeping `Funded`, full payouts transitioning to `Closed` (REQ-10, REQ-11), and conservation invariant checks at every step (REQ-12).
- [ ] 4.6 Add `#[test]` cases verifying `EscrowError` implements `std::fmt::Display` and `std::error::Error`.

## 5. Verification
- [ ] 5.1 Run `cargo test` and verify all integration tests in `tests/escrow_test.rs` compile and pass under Rust 2024 edition.

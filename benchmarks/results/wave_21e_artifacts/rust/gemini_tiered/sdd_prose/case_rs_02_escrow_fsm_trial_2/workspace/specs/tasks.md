# Tasks: `escrow_rs` Escrow Ledger Crate

## 1. Crate Manifest & Project Structure

- [ ] 1.1 Create or verify `Cargo.toml` for package `escrow_rs` targeting Rust `edition = "2024"` with zero external dependencies.

## 2. Public Data Model & Error Types (`src/lib.rs`)

- [ ] 2.1 Define public types `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), `EscrowEvent`, and `EscrowLedger` with exact field names, `i64` cent types, and required derives (`Debug`, `Clone`, `Copy` on enums, `PartialEq`, `Eq`).
- [ ] 2.2 Define `EscrowError` with all six variants (`InvalidPrincipal`, `InvalidAmount`, `EscrowClosed`, `EscrowFrozen`, `InvalidStateTransition`, `ArithmeticOverflow`) and implement `std::fmt::Display` and `std::error::Error`.

## 3. Core Escrow Logic (`src/lib.rs`)

- [ ] 3.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` returning `Err(EscrowError::InvalidPrincipal { principal_cents })` when `principal_cents <= 0`, and otherwise returning a `Funded` `EscrowLedger` with `held_cents == principal_cents`, zero `released_cents`/`refunded_cents`, and empty `applied_event_ids` (REQ-1.1, REQ-1.2).
- [ ] 3.2 Implement the highest-precedence idempotency check in `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` to return `Ok(ledger.clone())` whenever `event.event_id` is already present in `ledger.applied_event_ids`, across `Funded`, `Frozen`, and `Closed` states (REQ-2.1).
- [ ] 3.3 Implement exhaustive `match (ledger.state, event.action)` dispatch handling `EscrowClosed` on `Closed` state (REQ-3.1), `EscrowFrozen` for `Release`/`Refund` while `Frozen` (REQ-5.1), `InvalidStateTransition` for `Freeze` while `Frozen` and `Unfreeze` while `Funded` (REQ-4.3, REQ-4.5), and `Freeze`/`Unfreeze` transitions with `amount_cents == 0` validation (REQ-4.1, REQ-4.2, REQ-4.4).
- [ ] 3.4 Implement private helper `apply_payout` for `Funded` `Release` and `Refund` events: validate `1 <= amount_cents <= held_cents` (REQ-5.2), compute balances exclusively with `checked_sub` and `checked_add` returning `EscrowError::ArithmeticOverflow` on overflow (REQ-6.1), transition to `EscrowState::Closed` iff `new_held == 0` (REQ-5.3, REQ-5.4), append `event.event_id` to a cloned `applied_event_ids`, and conserve `principal_cents == held_cents + released_cents + refunded_cents` without mutating the input ledger (REQ-6.2, REQ-6.3).

## 4. Integration Test Suite (`tests/escrow_test.rs`)

- [ ] 4.1 Write `#[test]` cases for `open_escrow`: valid positive principals initialize expected fields and empty `applied_event_ids`, while `0`, `-1`, `-500`, and `i64::MIN` return `Err(EscrowError::InvalidPrincipal { .. })` (REQ-1.1, REQ-1.2).
- [ ] 4.2 Write `#[test]` cases for partial and full `Release` and `Refund` payouts verifying exact cent conservation, `Funded` state retention when `held_cents > 0`, auto-transition to `Closed` when `held_cents == 0`, and `Err(EscrowError::InvalidAmount { .. })` for `0`, negative, and `> held_cents` amounts (REQ-5.2, REQ-5.3, REQ-5.4, REQ-6.2).
- [ ] 4.3 Write `#[test]` cases for the `Freeze`/`Unfreeze` lifecycle: `Funded -> Frozen -> Funded`, `EscrowFrozen` errors on `Release`/`Refund` while `Frozen`, `InvalidStateTransition` on double `Freeze` and `Unfreeze` while `Funded`, and `InvalidAmount` for non-zero amounts on `Freeze`/`Unfreeze` (REQ-4.1–REQ-4.5, REQ-5.1).
- [ ] 4.4 Write `#[test]` cases for idempotent duplicate `event_id` replay in `Funded`, `Frozen`, and `Closed` states (REQ-2.1) and terminal `EscrowClosed` rejection for all four `ActionKind` variants with unseen `event_id`s (REQ-3.1).
- [ ] 4.5 Write `#[test]` cases for `ArithmeticOverflow` using `i64::MAX` balances, immutability of the input `&EscrowLedger`, and `Display` / `std::error::Error` formatting on `EscrowError` variants (REQ-6.1, REQ-6.3).

## 5. Verification & Compliance

- [ ] 5.1 Audit `src/lib.rs` to verify zero floating-point types/operations and zero `unwrap()`, `expect()`, or `panic!()` calls (REQ-6.1, REQ-6.3).
- [ ] 5.2 Run `cargo test` and confirm all tests in `tests/escrow_test.rs` compile cleanly and pass under Rust 2024 edition.

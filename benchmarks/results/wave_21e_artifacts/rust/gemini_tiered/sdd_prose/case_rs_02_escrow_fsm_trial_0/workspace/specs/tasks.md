# Tasks: `escrow_rs` Escrow Ledger Crate

## 1. Project Setup & Crate Layout

- [x] 1.1 Create `Cargo.toml` for package `escrow_rs` targeting Rust `edition = "2024"` with no external runtime dependencies.
- [x] 1.2 Set up the library root `src/lib.rs` and integration test file `tests/escrow_test.rs`.

## 2. Public API Types & Error Implementations (`src/lib.rs`)

- [x] 2.1 Define `pub enum EscrowState` (`Funded`, `Frozen`, `Closed`) and `pub enum ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`) with `#[derive(Debug, Clone, Copy, PartialEq, Eq)]`.
- [x] 2.2 Define `pub struct EscrowEvent` (`event_id`, `action`, `amount_cents`) and `pub struct EscrowLedger` (`principal_cents`, `held_cents`, `released_cents`, `refunded_cents`, `state`, `applied_event_ids`) with `#[derive(Debug, Clone, PartialEq, Eq)]`.
- [x] 2.3 Define `pub enum EscrowError` (`InvalidPrincipal(i64)`, `EscrowClosed`, `EscrowFrozen`, `InvalidAmount(i64)`, `ArithmeticOverflow`) with `#[derive(Debug, Clone, PartialEq, Eq)]`, and implement `std::fmt::Display` and `std::error::Error`.

## 3. Core Escrow Logic (`src/lib.rs`)

- [x] 3.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` rejecting `principal_cents <= 0` with `EscrowError::InvalidPrincipal(principal_cents)` and initializing a `Funded` ledger with `held_cents == principal_cents`, zero released/refunded cents, and empty `applied_event_ids` (`REQ-01`, `REQ-02`).
- [x] 3.2 Implement private helper `apply_control_transition` to validate `event.amount_cents == 0` (`EscrowError::InvalidAmount`), clone the ledger with the target `EscrowState`, preserve all cent balances, and append `event.event_id` (`REQ-05`, `REQ-06`, `REQ-07`).
- [x] 3.3 Implement private helper `apply_payout` to reject `EscrowState::Frozen` (`EscrowError::EscrowFrozen`), validate `1 <= event.amount_cents <= ledger.held_cents` (`EscrowError::InvalidAmount`), update balances with `checked_sub` and `checked_add` (`EscrowError::ArithmeticOverflow`), transition to `EscrowState::Closed` iff `next_held == 0` (else `Funded`), and append `event.event_id` (`REQ-08`–`REQ-12`).
- [x] 3.4 Implement `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` performing idempotency-first duplicate `event_id` detection (`REQ-03`), `Closed` state guard (`REQ-04`), and `ActionKind` dispatch without mutating `&EscrowLedger` (`REQ-13`).

## 4. Integration Tests (`tests/escrow_test.rs`)

- [x] 4.1 Add tests for `open_escrow` covering valid positive principals and rejection of `0`, negative values, and `i64::MIN` (`REQ-01`, `REQ-02`).
- [x] 4.2 Add tests for partial and full `Release` and `Refund` payouts, automatic transition to `EscrowState::Closed` when `held_cents` reaches `0`, and strict conservation `held_cents + released_cents + refunded_cents == principal_cents` (`REQ-10`, `REQ-11`, `REQ-12`).
- [x] 4.3 Add tests verifying `Release` and `Refund` reject `0`, negative amounts, and amounts greater than `held_cents` with `EscrowError::InvalidAmount` (`REQ-09`).
- [x] 4.4 Add tests for `Freeze` and `Unfreeze` transitions, blocking payouts while `Frozen` (`EscrowError::EscrowFrozen`), resuming payouts after `Unfreeze`, repeated `Freeze`/`Unfreeze` with `amount_cents == 0`, and rejecting non-zero `amount_cents` (`REQ-05`–`REQ-08`).
- [x] 4.5 Add tests verifying `Closed` ledgers reject non-duplicate events for all `ActionKind` variants (`Release`, `Refund`, `Freeze`, `Unfreeze`) with `EscrowError::EscrowClosed` (`REQ-04`).
- [x] 4.6 Add tests verifying duplicate `event_id` replay returns `Ok(ledger.clone())` unchanged in `Funded`, `Frozen`, and `Closed` states even with differing `action` or `amount_cents` (`REQ-03`).
- [x] 4.7 Add tests verifying input `&EscrowLedger` immutability, `EscrowError::ArithmeticOverflow` on extreme `i64` balances, and `Display` / `std::error::Error` trait behavior (`REQ-12`, `REQ-13`).

## 5. Verification & Constitution Compliance

- [x] 5.1 Audit `src/lib.rs` to ensure zero uses of `unwrap()`, `expect()`, `panic!`, unchecked arithmetic, or floating-point types (`f32`/`f64`).
- [x] 5.2 Run `cargo test` and confirm all integration tests pass with zero warnings.

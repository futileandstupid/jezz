# Implementation Tasks: `escrow_rs`

## Phase 1: Crate Setup & Public Domain Model

- [x] 1.1 Create `Cargo.toml` with package `name = "escrow_rs"`, `version = "0.1.0"`, `edition = "2024"`, and zero external dependencies.
- [x] 1.2 Define authoritative public domain types in `src/lib.rs`: `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), `EscrowEvent` (`event_id`, `action`, `amount_cents`), and `EscrowLedger` (`principal_cents`, `held_cents`, `released_cents`, `refunded_cents`, `state`, `applied_event_ids`) with exact derives (`Debug`, `Clone`, `Copy` where specified, `PartialEq`, `Eq`).
- [x] 1.3 Define `EscrowError` (`InvalidPrincipal(i64)`, `LedgerClosed`, `InvalidAmount { action, amount_cents, held_cents }`, `InvalidStateTransition { state, action }`, `ArithmeticOverflow`) in `src/lib.rs` with required derives, and implement `std::fmt::Display` and `std::error::Error`.

## Phase 2: Core State Machine & Ledger Operations

- [x] 2.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` rejecting `principal_cents <= 0` with `EscrowError::InvalidPrincipal(principal_cents)` (REQ-01) and initializing a `Funded` ledger with `held_cents == principal_cents`, zero `released_cents`/`refunded_cents`, and empty `applied_event_ids` (REQ-02).
- [x] 2.2 Implement `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` with strict precedence: return `Ok(ledger.clone())` immediately if `event.event_id` is already in `ledger.applied_event_ids` regardless of state (REQ-03), then return `Err(EscrowError::LedgerClosed)` if `ledger.state == EscrowState::Closed` (REQ-04), then dispatch by `event.action`.
- [x] 2.3 Implement private helper `apply_control_action` for `ActionKind::Freeze` and `ActionKind::Unfreeze`: reject `event.amount_cents != 0` with `EscrowError::InvalidAmount` (REQ-05), transition `Funded -> Frozen` on `Freeze` (REQ-06) and `Frozen -> Funded` on `Unfreeze` (REQ-08), reject redundant transitions with `EscrowError::InvalidStateTransition` (REQ-07, REQ-09), and return a new ledger with `event.event_id` appended without mutating the input ledger (REQ-16).
- [x] 2.4 Implement private helper `apply_payout_action` for `ActionKind::Release` and `ActionKind::Refund`: reject non-`Funded` state with `EscrowError::InvalidStateTransition` (REQ-10), reject `event.amount_cents < 1 || event.amount_cents > ledger.held_cents` with `EscrowError::InvalidAmount` (REQ-11), compute updated balances using `checked_sub` and `checked_add` mapped to `EscrowError::ArithmeticOverflow` (REQ-12, REQ-13, REQ-14, REQ-15), set `state = EscrowState::Closed` iff `next_held == 0`, and return a new ledger with `event.event_id` appended (REQ-16).

## Phase 3: Integration Test Suite (`tests/escrow_test.rs`)

- [x] 3.1 Add `#[test]` cases in `tests/escrow_test.rs` for `open_escrow`: positive principals (`1`, `10_000`, `i64::MAX`) initialize valid `Funded` ledgers, and non-positive principals (`0`, `-1`, `-500`, `i64::MIN`) return `Err(EscrowError::InvalidPrincipal(v))` (REQ-01, REQ-02).
- [x] 3.2 Add `#[test]` cases for partial and full `Release`/`Refund` payouts verifying exact integer cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`), `applied_event_ids` ordering, and auto-transition to `Closed` iff `held_cents == 0` (REQ-12, REQ-13, REQ-14).
- [x] 3.3 Add `#[test]` cases verifying idempotent replay of an already-applied `event_id` in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` unchanged (REQ-03).
- [x] 3.4 Add `#[test]` cases for `Freeze` and `Unfreeze` lifecycle: `Funded -> Frozen`, blocked `Release`/`Refund` while `Frozen`, `Frozen -> Funded` resuming payouts, non-zero amount rejection (`InvalidAmount`), and redundant `Freeze`/`Unfreeze` rejection (`InvalidStateTransition`) (REQ-05 through REQ-10).
- [x] 3.5 Add `#[test]` cases for out-of-range payout amounts (`0`, `-50`, `held_cents + 1`) returning `InvalidAmount` (REQ-11) and for a `Closed` ledger rejecting all new `Release`, `Refund`, `Freeze`, and `Unfreeze` events with `LedgerClosed` (REQ-04).
- [x] 3.6 Add `#[test]` cases for checked arithmetic overflow (`released_cents == i64::MAX`, `refunded_cents == i64::MAX` returning `ArithmeticOverflow`), input `&EscrowLedger` immutability on both `Ok` and `Err`, and `std::fmt::Display` + `std::error::Error` coverage for every `EscrowError` variant (REQ-15, REQ-16).

## Phase 4: Verification & Quality Audit

- [x] 4.1 Audit `src/lib.rs` to confirm exact API signature parity with `spec.md`, zero floating-point types, and zero `unwrap()`, `expect()`, or `panic!` calls.
- [x] 4.2 Run `cargo test` and confirm the crate compiles cleanly on Rust 2024 edition with all integration tests in `tests/escrow_test.rs` passing.

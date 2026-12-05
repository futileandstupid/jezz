# tasks.md
# Implementation Tasks: `escrow_rs` Crate

## Phase 1: Crate Setup & Public API Types

- [ ] 1.1 Create `Cargo.toml` for crate `escrow_rs` targeting Rust `edition = "2024"` with no external dependencies.
- [ ] 1.2 Define `EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, and `EscrowError` in `src/lib.rs` with the exact public fields, variants, and `#[derive(Debug, Clone, Copy/PartialEq, Eq)]` attributes specified in `spec.md` and `design.md`.
- [ ] 1.3 Implement `std::fmt::Display` and `std::error::Error` for `EscrowError` in `src/lib.rs` covering all six error variants.

## Phase 2: State Machine & Ledger Logic (`src/lib.rs`)

- [ ] 2.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` to reject `principal_cents <= 0` with `Err(EscrowError::InvalidPrincipal(principal_cents))` and initialize a `Funded` ledger with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, and empty `applied_event_ids` (REQ-1, REQ-2).
- [ ] 2.2 Implement the initial guards in `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`: return `Ok(ledger.clone())` immediately if `ledger.applied_event_ids` contains `event.event_id` (REQ-3), and return `Err(EscrowError::EscrowClosed)` if `ledger.state == EscrowState::Closed` (REQ-4).
- [ ] 2.3 Implement `ActionKind::Freeze` and `ActionKind::Unfreeze` transitions in `apply_escrow_event`: reject `event.amount_cents != 0` with `Err(EscrowError::InvalidAmount(event.amount_cents))`, validate `(Funded, Freeze) -> Frozen` and `(Frozen, Unfreeze) -> Funded` (returning `Err(EscrowError::InvalidStateTransition { state, action })` otherwise), preserve balances, and append `event.event_id` (REQ-5, REQ-6, REQ-7, REQ-8).
- [ ] 2.4 Implement `ActionKind::Release` and `ActionKind::Refund` transitions in `apply_escrow_event` via a shared private `apply_payout` helper: reject `EscrowState::Frozen` with `Err(EscrowError::EscrowFrozen)`, reject `amount_cents < 1` with `Err(EscrowError::InvalidAmount(event.amount_cents))`, reject `amount_cents > ledger.held_cents` with `Err(EscrowError::InsufficientHeldFunds { requested_cents, held_cents })`, update balances with `checked_sub` and `checked_add` without `unwrap()`/`expect()`/`panic!`, append `event.event_id`, and transition `state` to `EscrowState::Closed` if and only if `new_held == 0` (REQ-9, REQ-10, REQ-11, REQ-12).

## Phase 3: Integration Tests & Verification (`tests/escrow_test.rs`)

- [ ] 3.1 Write integration tests in `tests/escrow_test.rs` verifying `open_escrow` with positive, zero, and negative `principal_cents` values (REQ-1, REQ-2).
- [ ] 3.2 Write integration tests verifying idempotent duplicate `event_id` replay in `Funded`, `Frozen`, and `Closed` states, as well as rejection of non-duplicate events when `Closed` (REQ-3, REQ-4).
- [ ] 3.3 Write integration tests verifying `Freeze` and `Unfreeze` transitions, non-zero amount rejection (`InvalidAmount`), and invalid state transitions (`InvalidStateTransition`) (REQ-5, REQ-6, REQ-7, REQ-8).
- [ ] 3.4 Write integration tests verifying `Release` and `Refund` payouts: `Frozen` rejection (`EscrowFrozen`), out-of-bounds amounts (`<= 0` and `> held_cents`), partial payouts keeping `Funded`, full payout auto-closing to `Closed`, and strict principal conservation (`held_cents + released_cents + refunded_cents == principal_cents`) after every transition (REQ-9, REQ-10, REQ-11, REQ-12).
- [ ] 3.5 Write tests verifying `EscrowError` `Display` and `std::error::Error` implementations, audit `src/lib.rs` to ensure zero `unwrap()`/`expect()`/`panic!` calls, and run `cargo test` to verify all tests pass.

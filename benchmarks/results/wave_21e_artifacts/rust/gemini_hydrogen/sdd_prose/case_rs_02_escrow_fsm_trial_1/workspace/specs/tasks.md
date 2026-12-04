# Tasks: escrow_rs

## Phase 1: Crate Setup & Manifest
- [ ] 1.1 Create `Cargo.toml` for package `escrow_rs` targeting Rust `edition = "2024"` with zero external runtime dependencies.
- [ ] 1.2 Create `src/lib.rs` module scaffold ensuring zero-panic library code (no `unwrap()`, `expect()`, or `panic!()`).

## Phase 2: Public API Types & Error Model (`src/lib.rs`)
- [ ] 2.1 Define `EscrowState` (`Funded`, `Frozen`, `Closed`) and `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`) with `#[derive(Debug, Clone, Copy, PartialEq, Eq)]`.
- [ ] 2.2 Define `EscrowEvent` (`event_id: String`, `action: ActionKind`, `amount_cents: i64`) and `EscrowLedger` (`principal_cents: i64`, `held_cents: i64`, `released_cents: i64`, `refunded_cents: i64`, `state: EscrowState`, `applied_event_ids: Vec<String>`) with `#[derive(Debug, Clone, PartialEq, Eq)]`.
- [ ] 2.3 Define `EscrowError` variants (`InvalidPrincipal`, `EscrowClosed`, `InvalidStateTransition`, `InvalidAmount`, `ArithmeticOverflow`) with `#[derive(Debug, Clone, PartialEq, Eq)]` and implement `std::fmt::Display` and `std::error::Error`.

## Phase 3: Core Escrow Ledger Logic (`src/lib.rs`)
- [ ] 3.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` rejecting `principal_cents <= 0` with `EscrowError::InvalidPrincipal` (REQ-1) and initializing `Funded` state with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, and empty `applied_event_ids` (REQ-2).
- [ ] 3.2 Implement the idempotency guard in `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` to return `Ok(ledger.clone())` when `event.event_id` is already in `ledger.applied_event_ids` across `Funded`, `Frozen`, and `Closed` states (REQ-3).
- [ ] 3.3 Implement the closed-state guard in `apply_escrow_event` to return `Err(EscrowError::EscrowClosed)` for non-duplicate events when `ledger.state == EscrowState::Closed` (REQ-4).
- [ ] 3.4 Implement `Freeze` and `Unfreeze` transitions in `apply_escrow_event`, enforcing `amount_cents == 0` (REQ-5), `Funded -> Frozen` for `Freeze` (REQ-6), `Frozen -> Funded` for `Unfreeze` (REQ-7), preserving all cent balances, and appending `event.event_id`.
- [ ] 3.5 Implement shared internal helper `apply_payout` for `ActionKind::Release` and `ActionKind::Refund`, enforcing `EscrowState::Funded` (REQ-8), `1 <= amount_cents <= held_cents` (REQ-9), checked `i64` arithmetic (`checked_sub` / `checked_add`) conserving `principal_cents == held_cents + released_cents + refunded_cents` (REQ-11), and auto-closing to `EscrowState::Closed` iff `new_held == 0` (REQ-10).

## Phase 4: Integration Tests & Verification (`tests/escrow_test.rs`)
- [ ] 4.1 Add tests for `open_escrow` covering positive principals (`1`, `10000`, `i64::MAX`) and non-positive principals (`0`, `-500`, `i64::MIN`) (US-1, REQ-1, REQ-2).
- [ ] 4.2 Add tests for partial and full `Release`/`Refund` payouts, principal conservation, and automatic transition to `EscrowState::Closed` when `held_cents == 0` (US-3, REQ-9, REQ-10, REQ-11).
- [ ] 4.3 Add tests for idempotent replay of existing `event_id`s in `Funded`, `Frozen`, and `Closed` states, verifying no state or balance mutation (US-2, REQ-3).
- [ ] 4.4 Add tests verifying that a `Closed` ledger rejects new `event_id`s for all `ActionKind` variants (`Release`, `Refund`, `Freeze`, `Unfreeze`) (REQ-4).
- [ ] 4.5 Add tests for `Freeze` and `Unfreeze` workflows, verifying payouts and duplicate `Freeze` fail while `Frozen`, `Unfreeze` fails while `Funded`, and payouts succeed after `Unfreeze` (US-4, REQ-6, REQ-7, REQ-8).
- [ ] 4.6 Add tests for invalid amounts (`amount_cents != 0` on `Freeze`/`Unfreeze`; `amount_cents <= 0` or `amount_cents > held_cents` on `Release`/`Refund`) and run `cargo test` to verify all tests pass (REQ-5, REQ-9).
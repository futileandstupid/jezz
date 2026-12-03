# Implementation Tasks: `escrow_rs`

## Phase 1: Project Setup & Domain Types

- [x] 1.1 Create `Cargo.toml` for package `escrow_rs` targeting Rust `edition = "2024"` with zero external dependencies.
- [x] 1.2 Define public enums `EscrowState` (`Funded`, `Frozen`, `Closed`) and `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`) with `#[derive(Debug, Clone, Copy, PartialEq, Eq)]` in `src/lib.rs`.
- [x] 1.3 Define public structs `EscrowEvent` (`event_id: String`, `action: ActionKind`, `amount_cents: i64`) and `EscrowLedger` (`principal_cents: i64`, `held_cents: i64`, `released_cents: i64`, `refunded_cents: i64`, `state: EscrowState`, `applied_event_ids: Vec<String>`) with `#[derive(Debug, Clone, PartialEq, Eq)]` in `src/lib.rs`.
- [x] 1.4 Define public error enum `EscrowError` (`InvalidPrincipal`, `ClosedEscrow`, `InvalidAmount`, `InvalidStateTransition`, `ArithmeticOverflow`) with `#[derive(Debug, Clone, PartialEq, Eq)]` and implement `std::fmt::Display` and `std::error::Error` in `src/lib.rs`.

## Phase 2: Core State Machine (`src/lib.rs`)

- [x] 2.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` validating `principal_cents > 0` (`Err(EscrowError::InvalidPrincipal)` otherwise) and initializing `held_cents = principal_cents`, `released_cents = 0`, `refunded_cents = 0`, `state = EscrowState::Funded`, and empty `applied_event_ids` (REQ-001, REQ-002).
- [x] 2.2 Implement idempotency and terminal state guards at the entry of `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`: return `Ok(ledger.clone())` when `event.event_id` is already in `ledger.applied_event_ids` in any state (REQ-003), and return `Err(EscrowError::ClosedEscrow)` when `ledger.state == EscrowState::Closed` for non-duplicate events (REQ-004).
- [x] 2.3 Implement control action dispatch (`ActionKind::Freeze`, `ActionKind::Unfreeze`) in `apply_escrow_event`: return `Err(EscrowError::InvalidAmount)` if `event.amount_cents != 0` (REQ-005), transition `Funded -> Frozen` on `Freeze` (REQ-006) and `Frozen -> Funded` on `Unfreeze` (REQ-008) appending `event.event_id`, and return `Err(EscrowError::InvalidStateTransition)` on `Frozen + Freeze` (REQ-007) or `Funded + Unfreeze` (REQ-009).
- [x] 2.4 Implement shared helper `apply_payout(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` and payout dispatch (`ActionKind::Release`, `ActionKind::Refund`): return `Err(EscrowError::InvalidStateTransition)` when `ledger.state != EscrowState::Funded` (REQ-010), return `Err(EscrowError::InvalidAmount)` when `event.amount_cents < 1 || event.amount_cents > ledger.held_cents` (REQ-011), update `held_cents` and `released_cents`/`refunded_cents` via `checked_sub`/`checked_add` (`EscrowError::ArithmeticOverflow`), set `state = EscrowState::Closed` iff `new_held == 0` (REQ-012, REQ-013), and append `event.event_id`.
- [x] 2.5 Audit `src/lib.rs` to verify principal conservation (`principal_cents == held_cents + released_cents + refunded_cents`), exact `i64` integer arithmetic with no floating-point types, and zero `unwrap()`, `expect()`, or `panic!()` calls (REQ-014).

## Phase 3: Integration Tests & Verification (`tests/escrow_test.rs`)

- [x] 3.1 Add `#[test]` cases in `tests/escrow_test.rs` for `open_escrow`: valid positive principal (`10_000`) and invalid principals (`0`, `-500`, `i64::MIN`).
- [x] 3.2 Add `#[test]` cases for partial `Release` followed by full `Refund` (`Funded -> Funded -> Closed`), asserting exact field values, `applied_event_ids`, and `principal_cents == held_cents + released_cents + refunded_cents` after every step.
- [x] 3.3 Add `#[test]` cases for `Freeze` and `Unfreeze` control flows: `Freeze` (`amount_cents == 0`) blocks `Release`/`Refund` (`InvalidStateTransition`), `Unfreeze` (`amount_cents == 0`) restores `Funded` and allows payouts, non-zero control amounts return `InvalidAmount`, and `Frozen + Freeze` / `Funded + Unfreeze` return `InvalidStateTransition`.
- [x] 3.4 Add `#[test]` cases for out-of-bounds payout amounts (`0`, negative, `held_cents + 1`) returning `Err(EscrowError::InvalidAmount)`.
- [x] 3.5 Add `#[test]` cases for idempotency in `Funded`, `Frozen`, and `Closed` states (replaying an existing `event_id` returns `Ok(ledger.clone())` unchanged) and terminal rejection (new `event_id` on `Closed` ledger returns `Err(EscrowError::ClosedEscrow)` for all `ActionKind` variants).
- [x] 3.6 Run `cargo test` and verify all integration tests in `tests/escrow_test.rs` compile cleanly and pass.

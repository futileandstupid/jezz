# Tasks: `escrow_rs`

## Phase 1: Crate Setup & Public API Definitions

- [x] 1.1 Configure `Cargo.toml` for the `escrow_rs` library crate with `edition = "2024"` and zero runtime dependencies.
- [x] 1.2 Define `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), and `EscrowError` (`InvalidPrincipal`, `EscrowClosed`, `InvalidAmount`, `InsufficientFunds`, `InvalidStateTransition`, `Overflow`) in `src/lib.rs` with `#[derive(Debug, Clone, Copy, PartialEq, Eq)]` (and `Clone` on `EscrowError`).
- [x] 1.3 Define `EscrowEvent` (`event_id: String`, `action: ActionKind`, `amount_cents: i64`) and `EscrowLedger` (`principal_cents: i64`, `held_cents: i64`, `released_cents: i64`, `refunded_cents: i64`, `state: EscrowState`, `applied_event_ids: Vec<String>`) in `src/lib.rs` with `#[derive(Debug, Clone, PartialEq, Eq)]`.

## Phase 2: Escrow Initialization & State Machine Logic

- [x] 2.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs` to reject `principal_cents <= 0` with `Err(EscrowError::InvalidPrincipal)` and initialize `Funded` ledgers with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, and empty `applied_event_ids` (REQ-01, REQ-02).
- [x] 2.2 Implement idempotency and closed-state guards at the start of `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs`, returning `Ok(ledger.clone())` when `event.event_id` is in `ledger.applied_event_ids` across all states and `Err(EscrowError::EscrowClosed)` for non-duplicate events when `ledger.state == EscrowState::Closed` (REQ-03, REQ-04).
- [x] 2.3 Implement the shared `apply_control_transition` helper in `src/lib.rs` for `ActionKind::Freeze` and `ActionKind::Unfreeze` to enforce `amount_cents == 0` (`InvalidAmount`), validate `Funded -> Frozen` and `Frozen -> Funded` transitions (`InvalidStateTransition`), preserve balances, and append `event.event_id` to `applied_event_ids` (REQ-05, REQ-06, REQ-07, REQ-08, REQ-09).
- [x] 2.4 Implement the shared `apply_payout` helper in `src/lib.rs` for `ActionKind::Release` and `ActionKind::Refund` to require `EscrowState::Funded` (`InvalidStateTransition` when `Frozen`), validate `amount_cents > 0` (`InvalidAmount`) and `amount_cents <= ledger.held_cents` (`InsufficientFunds`), update balances with `checked_sub`/`checked_add` mapping `None` to `EscrowError::Overflow`, transition to `EscrowState::Closed` iff `new_held == 0`, and append `event.event_id` to `applied_event_ids` (REQ-10, REQ-11, REQ-12, REQ-13, REQ-14).
- [x] 2.5 Dispatch `ActionKind` variants in `apply_escrow_event` to `apply_control_transition` and `apply_payout`, ensuring zero `unwrap()`, `expect()`, `panic!()`, or floating-point types anywhere in `src/lib.rs` (REQ-15, REQ-16).

## Phase 3: Integration Tests (`tests/escrow_test.rs`)

- [x] 3.1 Add tests in `tests/escrow_test.rs` for `open_escrow` covering valid positive principal (`10_000`) and rejection of `0`, `-500`, and `i64::MIN` with `EscrowError::InvalidPrincipal` (REQ-01, REQ-02).
- [x] 3.2 Add tests in `tests/escrow_test.rs` for partial `Release` followed by full `Refund` and direct full `Release`, verifying automatic transition to `EscrowState::Closed` when `held_cents == 0`, `applied_event_ids` ordering, and `held_cents + released_cents + refunded_cents == principal_cents` conservation (REQ-13, REQ-14, REQ-16).
- [x] 3.3 Add tests in `tests/escrow_test.rs` for idempotency of duplicate `event_id` in `Funded`, `Frozen`, and `Closed` states, and rejection of new `event_id` in `Closed` state with `EscrowError::EscrowClosed` (REQ-03, REQ-04).
- [x] 3.4 Add tests in `tests/escrow_test.rs` for `Freeze` and `Unfreeze` lifecycle: blocking `Release`/`Refund` while `Frozen` (`InvalidStateTransition`), rejecting double `Freeze` or `Unfreeze` while `Funded` (`InvalidStateTransition`), rejecting non-zero `amount_cents` (`InvalidAmount`), and resuming payouts after `Unfreeze` (REQ-05 through REQ-10).
- [x] 3.5 Add tests in `tests/escrow_test.rs` for payout validation (`InvalidAmount` for `0` and negative amounts, `InsufficientFunds` when `amount_cents > held_cents`) and checked arithmetic overflow returning `Err(EscrowError::Overflow)` when `checked_add` would exceed `i64::MAX` (REQ-11, REQ-12, REQ-15).

## Phase 4: Verification & Compliance

- [x] 4.1 Run `cargo test` and verify all integration tests in `tests/escrow_test.rs` pass with zero warnings or failures.
- [x] 4.2 Audit `src/lib.rs` to confirm no `unwrap()`, `expect()`, `panic!()`, or floating-point arithmetic (`f32`/`f64`) exist and all public signatures match `spec.md` and `design.md`.

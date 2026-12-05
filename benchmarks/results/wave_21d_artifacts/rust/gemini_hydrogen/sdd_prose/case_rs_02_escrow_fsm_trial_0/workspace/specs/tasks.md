# Tasks: `escrow_rs`

## Phase 1: Crate Setup & Domain Types

- [x] 1.1 Configure `Cargo.toml` for the `escrow_rs` library crate targeting Rust `edition = "2024"` with zero external runtime dependencies.
- [x] 1.2 Define public domain types in `src/lib.rs` matching `spec.md` and `design.md`: `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), `EscrowEvent`, and `EscrowLedger`.
- [x] 1.3 Define `EscrowError` in `src/lib.rs` with variants `InvalidPrincipal`, `ClosedLedger`, `InvalidState`, `InvalidAmount`, and `InsufficientHeldFunds`, and implement `std::fmt::Display` and `std::error::Error` without `unwrap()`, `expect()`, or `panic!`.

## Phase 2: State Machine & Arithmetic Implementation

- [x] 2.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs` to validate `principal_cents > 0` (`Err(EscrowError::InvalidPrincipal)` otherwise) and initialize `EscrowLedger` in `EscrowState::Funded` with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, and empty `applied_event_ids` (REQ-1, REQ-2).
- [x] 2.2 Implement idempotency and terminal-state guards at the entry of `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs`: return `Ok(ledger.clone())` if `event.event_id` is in `ledger.applied_event_ids` regardless of state (REQ-3), and return `Err(EscrowError::ClosedLedger)` for new events when `ledger.state == EscrowState::Closed` (REQ-4).
- [x] 2.3 Implement shared internal helper `apply_control_transition` in `src/lib.rs` for `ActionKind::Freeze` and `ActionKind::Unfreeze` to enforce `event.amount_cents == 0` (`EscrowError::InvalidAmount`), validate the required prior state (`Funded` -> `Frozen` for `Freeze`, `Frozen` -> `Funded` for `Unfreeze`, else `EscrowError::InvalidState`), and append `event.event_id` to `applied_event_ids` (REQ-5, REQ-6, REQ-7).
- [x] 2.4 Implement shared internal helper `apply_payout` in `src/lib.rs` for `ActionKind::Release` and `ActionKind::Refund` to require `ledger.state == EscrowState::Funded` (`EscrowError::InvalidState`), validate `event.amount_cents > 0` (`EscrowError::InvalidAmount`) and `event.amount_cents <= ledger.held_cents` (`EscrowError::InsufficientHeldFunds`), update balances with exact checked `i64` arithmetic (`checked_sub` / `checked_add`), transition to `EscrowState::Closed` iff `held_cents == 0`, and append `event.event_id` to `applied_event_ids` (REQ-8, REQ-9, REQ-10).

## Phase 3: Integration Tests (`tests/escrow_test.rs`)

- [x] 3.1 Add tests in `tests/escrow_test.rs` for `open_escrow`: positive `principal_cents` initialization and rejection of `0` and negative values with `EscrowError::InvalidPrincipal` (REQ-1, REQ-2).
- [x] 3.2 Add tests in `tests/escrow_test.rs` for partial and full `Release` and `Refund` payouts verifying `principal_cents == held_cents + released_cents + refunded_cents` cent conservation, `Funded` retention while `held_cents > 0`, and `Closed` transition when `held_cents == 0` (REQ-9, REQ-10).
- [x] 3.3 Add tests in `tests/escrow_test.rs` for idempotent duplicate `event_id` replay across `Funded`, `Frozen`, and `Closed` states (REQ-3).
- [x] 3.4 Add tests in `tests/escrow_test.rs` for `Freeze` and `Unfreeze` transitions with `amount_cents == 0`, rejection of non-zero amounts (`EscrowError::InvalidAmount`), and rejection of invalid source states (`Freeze` when `Frozen`, `Unfreeze` when `Funded` -> `EscrowError::InvalidState`) (REQ-5, REQ-6, REQ-7).
- [x] 3.5 Add tests in `tests/escrow_test.rs` for rejecting `Release` and `Refund` while `Frozen` (`EscrowError::InvalidState`), rejecting any new `event_id` while `Closed` (`EscrowError::ClosedLedger`), and rejecting payout amounts `<= 0` (`EscrowError::InvalidAmount`) or `> held_cents` (`EscrowError::InsufficientHeldFunds`) (REQ-4, REQ-8, REQ-9).

## Phase 4: Verification

- [x] 4.1 Run `cargo test` to verify all integration tests in `tests/escrow_test.rs` pass.
- [x] 4.2 Verify `src/lib.rs` contains no floating-point types and no `unwrap()`, `expect()`, or `panic!` calls (REQ-10).

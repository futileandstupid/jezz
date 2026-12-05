# Implementation Tasks: `escrow_rs` Escrow Ledger Crate

## 1. Crate Manifest & Project Structure

- [ ] 1.1 Create `Cargo.toml` configuring the `escrow_rs` library crate with `edition = "2024"` and zero runtime dependencies (REQ-15).
- [ ] 1.2 Ensure the crate layout matches `design.md` (`Cargo.toml`, `src/lib.rs`, `tests/escrow_test.rs`).

## 2. Public Types & Error Definitions (`src/lib.rs`)

- [ ] 2.1 Define and export `EscrowState` (`Funded`, `Frozen`, `Closed`) and `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`) with `#[derive(Debug, Clone, PartialEq, Eq)]` in `src/lib.rs`.
- [ ] 2.2 Define and export `EscrowEvent` (`event_id: String`, `action: ActionKind`, `amount_cents: i64`) and `EscrowLedger` (`principal_cents: i64`, `held_cents: i64`, `released_cents: i64`, `refunded_cents: i64`, `state: EscrowState`, `applied_event_ids: Vec<String>`) with `#[derive(Debug, Clone, PartialEq, Eq)]` in `src/lib.rs`.
- [ ] 2.3 Define and export `EscrowError` with explicit variants (`InvalidPrincipal`, `EscrowClosed`, `InvalidStateTransition`, `NonZeroControlAmount`, `InvalidPayoutAmount`, `ArithmeticOverflow`) deriving `Debug, Clone, PartialEq, Eq`, and implement `std::fmt::Display` and `std::error::Error` (US-5, REQ-15).

## 3. State Machine & Pure Transition Logic (`src/lib.rs`)

- [ ] 3.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` rejecting `principal_cents <= 0` with `EscrowError::InvalidPrincipal` and initializing a `Funded` ledger with `held_cents == principal_cents`, zero payouts, and empty `applied_event_ids` (REQ-01, REQ-02, REQ-14).
- [ ] 3.2 Implement private helper `with_state_and_event` to immutably clone the ledger, update `state`, and append `event_id` to `applied_event_ids`.
- [ ] 3.3 Implement private helper `apply_payout` validating `1 <= amount_cents <= ledger.held_cents`, updating `held_cents` and `released_cents`/`refunded_cents` via `i64::checked_sub` and `i64::checked_add`, transitioning to `EscrowState::Closed` iff `new_held == 0`, and appending `event_id` (REQ-11, REQ-12, REQ-13, REQ-14).
- [ ] 3.4 Implement `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` with strict validation precedence: (1) idempotent `Ok(ledger.clone())` when `event.event_id` is in `applied_event_ids` regardless of state, (2) `Err(EscrowError::EscrowClosed)` when `ledger.state == EscrowState::Closed`, and (3) table-driven `match (&ledger.state, &event.action)` handling `Freeze`, `Unfreeze` (requiring `amount_cents == 0`), `Release`, `Refund`, and `InvalidStateTransition` (REQ-03 through REQ-13).

## 4. Integration Test Suite (`tests/escrow_test.rs`)

- [ ] 4.1 Create `tests/escrow_test.rs` with a shared `assert_invariants(&EscrowLedger)` helper verifying `held_cents + released_cents + refunded_cents == principal_cents`, non-negative balances, and `(state == EscrowState::Closed) == (held_cents == 0)` (REQ-14, REQ-16).
- [ ] 4.2 Add tests `open_escrow_valid_positive_principal` and `open_escrow_rejects_zero_and_negative` covering `open_escrow` normal and boundary/negative inputs (REQ-01, REQ-02).
- [ ] 4.3 Add tests `partial_release_keeps_funded`, `mixed_release_and_final_refund_closes_escrow`, and `full_single_release_and_full_single_refund_close_escrow` verifying payout accounting, closure transitions, and cent conservation (REQ-12, REQ-13, REQ-14).
- [ ] 4.4 Add tests `freeze_blocks_payouts_until_unfreeze`, `freeze_and_unfreeze_invalid_state_transitions`, and `freeze_and_unfreeze_reject_nonzero_amount` verifying dispute hold transitions and guard errors (REQ-05, REQ-06, REQ-07, REQ-08, REQ-09, REQ-10).
- [ ] 4.5 Add tests `release_and_refund_reject_out_of_range_amounts`, `duplicate_event_id_is_idempotent_in_all_states`, `closed_escrow_rejects_any_new_event`, and `error_display_and_std_error_trait` covering payout bounds, idempotency across `Funded`/`Frozen`/`Closed`, terminal closure enforcement, and error trait formatting (REQ-03, REQ-04, REQ-10, REQ-11, US-5).

## 5. Verification & Constitution Compliance

- [ ] 5.1 Run `cargo test` and verify all integration tests in `tests/escrow_test.rs` compile cleanly under Rust 2024 edition and pass without warnings (REQ-15, REQ-16).
- [ ] 5.2 Audit `src/lib.rs` to confirm zero `unwrap()`, `expect()`, `panic!()`, or floating-point types/operations exist in library code, and toggle all completed items in `tasks.md` to `- [x]` (REQ-14, REQ-15).

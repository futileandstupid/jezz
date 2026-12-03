# Tasks: `escrow_rs` — Deterministic Integer-Cent Escrow Ledger

## Phase 1: Crate Setup & Public Domain Types

- [x] 1.1 Verify or configure `Cargo.toml` for the `escrow_rs` library crate targeting Rust `edition = "2024"` with zero external dependencies.
- [x] 1.2 Define the public domain types in `src/lib.rs` with exact names, fields, and derives (`Debug`, `Clone`, `Copy` where specified, `PartialEq`, `Eq`): `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), `EscrowEvent`, and `EscrowLedger`.
- [x] 1.3 Define `EscrowError` in `src/lib.rs` with all exact variants (`InvalidPrincipal`, `EscrowClosed`, `InvalidStateTransition`, `NonZeroAdministrativeAmount`, `InvalidPayoutAmount`, `ArithmeticOverflow`) and implement `std::fmt::Display` and `std::error::Error`.

## Phase 2: Core Escrow Ledger State Machine (`src/lib.rs`)

- [x] 2.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` rejecting `principal_cents <= 0` with `EscrowError::InvalidPrincipal` (REQ-001) and initializing a `Funded` ledger with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, and empty `applied_event_ids` (REQ-002).
- [x] 2.2 Implement the entry checks in `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`: first return `Ok(ledger.clone())` if `event.event_id` is already in `ledger.applied_event_ids` regardless of state or payload (REQ-003), then return `Err(EscrowError::EscrowClosed)` if `ledger.state == EscrowState::Closed` (REQ-004).
- [x] 2.3 Implement internal helper `apply_administrative_event` for `ActionKind::Freeze` and `ActionKind::Unfreeze`: reject `amount_cents != 0` with `EscrowError::NonZeroAdministrativeAmount` (REQ-005), transition `Funded -> Frozen` on `Freeze` (REQ-006) and `Frozen -> Funded` on `Unfreeze` (REQ-008) with unchanged balances and appended `event_id`, and reject invalid state transitions with `EscrowError::InvalidStateTransition` (REQ-007, REQ-009).
- [x] 2.4 Implement internal helper `apply_payout_event` for `ActionKind::Release` and `ActionKind::Refund`: reject non-`Funded` state with `EscrowError::InvalidStateTransition` (REQ-010), validate `1 <= amount_cents <= ledger.held_cents` or return `EscrowError::InvalidPayoutAmount` (REQ-011), update balances using `checked_sub` and `checked_add` returning `Err(EscrowError::ArithmeticOverflow)` on overflow (REQ-014, REQ-015), transition to `EscrowState::Closed` iff `new_held == 0` else `EscrowState::Funded` (REQ-012, REQ-013), and append `event.event_id` to `applied_event_ids`.

## Phase 3: Integration Test Suite (`tests/escrow_test.rs`)

- [x] 3.1 Add integration tests for `open_escrow` covering positive principals (`1`, `10_000`, `i64::MAX`) and invalid principals (`0`, `-500`, `i64::MIN`) (REQ-001, REQ-002).
- [x] 3.2 Add integration tests for partial and full `Release` and `Refund` flows (including mixed release + refund summing to principal, single-shot full payout closing the escrow, and conservation invariant `held_cents + released_cents + refunded_cents == principal_cents` after every step) (REQ-012, REQ-013, REQ-014).
- [x] 3.3 Add integration tests for payout validation rejecting `0`, negative amounts, and amounts exceeding `held_cents` for both `Release` and `Refund` with `EscrowError::InvalidPayoutAmount` (REQ-011).
- [x] 3.4 Add integration tests for `Freeze` and `Unfreeze` workflows: freezing `Funded`, blocking `Release`/`Refund`/`Freeze` while `Frozen`, rejecting `Unfreeze` while `Funded`, rejecting non-zero administrative amounts (`100`, `-1`) in both `Funded` and `Frozen`, and unfreezing back to `Funded` to resume payouts (REQ-005 through REQ-010).
- [x] 3.5 Add integration tests for idempotent event replay in `Funded`, `Frozen`, and `Closed` states (including replaying an applied `event_id` with differing action/amount payloads) verifying an unchanged clone is returned (REQ-003).
- [x] 3.6 Add integration tests verifying that a `Closed` escrow rejects any new `event_id` across all four `ActionKind` variants with `EscrowError::EscrowClosed` (REQ-004).
- [x] 3.7 Add integration tests verifying `EscrowError::ArithmeticOverflow` on synthetic `EscrowLedger` inputs that trigger checked integer overflow, plus `Display` and `std::error::Error` trait verification for every `EscrowError` variant (REQ-015).

## Phase 4: Verification & Governance Audit

- [x] 4.1 Audit `src/lib.rs` to confirm zero `unwrap()`, `expect()`, `panic!`, `unreachable!`, unchecked monetary arithmetic, or floating-point types exist in library code (REQ-014, REQ-015).
- [x] 4.2 Run `cargo test` and verify all integration tests in `tests/escrow_test.rs` compile cleanly under Rust 2024 edition and pass without warnings.

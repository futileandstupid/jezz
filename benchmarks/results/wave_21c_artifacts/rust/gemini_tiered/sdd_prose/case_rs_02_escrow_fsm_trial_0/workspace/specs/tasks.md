# Tasks: `escrow_rs`

## Phase 1: Crate Setup & Public API Types

- [x] 1.1 Configure `Cargo.toml` for package `escrow_rs` using Rust `edition = "2024"` with zero external dependencies.
- [x] 1.2 Define and export the public domain enums and structs in `src/lib.rs` with exact derives, visibility, and field names: `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), `EscrowEvent` (`event_id`, `action`, `amount_cents`), and `EscrowLedger` (`principal_cents`, `held_cents`, `released_cents`, `refunded_cents`, `state`, `applied_event_ids`).
- [x] 1.3 Define and export `EscrowError` (`InvalidPrincipal(i64)`, `EscrowClosed`, `InvalidState { state, action }`, `InvalidAmount { action, amount_cents, held_cents }`, `ArithmeticOverflow`) in `src/lib.rs` and implement `std::fmt::Display` and `std::error::Error` for all variants.

## Phase 2: Core State Machine Implementation (`src/lib.rs`)

- [x] 2.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` rejecting `principal_cents <= 0` with `EscrowError::InvalidPrincipal(principal_cents)` (REQ-01) and initializing a `Funded` ledger with `held_cents == principal_cents`, zero `released_cents`/`refunded_cents`, and empty `applied_event_ids` (REQ-02).
- [x] 2.2 Implement private helper `apply_state_toggle(ledger, event, required_state, next_state)` to validate `event.amount_cents == 0` (REQ-05), enforce `ledger.state == required_state` (REQ-07, REQ-09), and return a cloned `EscrowLedger` with `next_state` and `event.event_id` appended (REQ-06, REQ-08).
- [x] 2.3 Implement private helper `apply_payout(ledger, event)` to enforce `ledger.state == EscrowState::Funded` (REQ-10), validate `1 <= event.amount_cents <= ledger.held_cents` (REQ-11), compute updated `held_cents`, `released_cents`, and `refunded_cents` via `i64::checked_sub` and `i64::checked_add` mapping overflow to `EscrowError::ArithmeticOverflow` (REQ-12, REQ-13, REQ-14), transition `state` to `EscrowState::Closed` iff `new_held == 0`, and append `event.event_id`.
- [x] 2.4 Implement `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` enforcing strict evaluation order: idempotent `event_id` deduplication returning `Ok(ledger.clone())` in any state (REQ-03), `EscrowState::Closed` guard returning `Err(EscrowError::EscrowClosed)` (REQ-04), and action dispatch to `apply_state_toggle` / `apply_payout`.
- [x] 2.5 Audit `src/lib.rs` to verify purity (no mutation of inputs), zero floating-point types (`f32`/`f64`), and zero panic constructs (`unwrap`, `expect`, `panic!`, `todo!`, `unimplemented!`, `unreachable!`).

## Phase 3: Integration Tests (`tests/escrow_test.rs`)

- [x] 3.1 Add tests for `open_escrow` covering valid positive principals (`1`, `10_000`, `i64::MAX`) and rejected non-positive principals (`0`, `-1`, `-500`, `i64::MIN`) (REQ-01, REQ-02).
- [x] 3.2 Add tests for `Release` and `Refund` payouts covering partial release, partial refund, interleaved release/refund closing the escrow when `held_cents == 0`, single-step full payout closure, exact cent conservation (`held + released + refunded == principal`), and out-of-bounds amount rejection (`0`, `-10`, `held_cents + 1`) (REQ-11, REQ-12, REQ-13).
- [x] 3.3 Add tests for `Freeze` and `Unfreeze` covering `Funded -> Frozen -> Funded` transitions, blocking `Release` and `Refund` while `Frozen`, rejecting `Freeze` while `Frozen` and `Unfreeze` while `Funded`, and rejecting non-zero `amount_cents` (`1`, `-1`) for both actions in `Funded` and `Frozen` states (REQ-05..REQ-10).
- [x] 3.4 Add tests for idempotent `event_id` replay in `Funded`, `Frozen`, and `Closed` states verifying `Ok(ledger.clone())` is returned with no duplicate `event_id` appended even when action or amount differs (REQ-03).
- [x] 3.5 Add tests for terminal `Closed` state enforcement verifying all four `ActionKind` variants with a new `event_id` return `Err(EscrowError::EscrowClosed)` (REQ-04).
- [x] 3.6 Add tests for checked arithmetic overflow (`released_cents = i64::MAX` and `refunded_cents = i64::MAX` with positive `held_cents` returning `Err(EscrowError::ArithmeticOverflow)`) (REQ-14), input immutability/purity, and `Display` / `std::error::Error` trait behavior for all `EscrowError` variants.

## Phase 4: Verification

- [x] 4.1 Run `cargo test` and confirm all unit and integration tests pass with zero warnings and zero failures.

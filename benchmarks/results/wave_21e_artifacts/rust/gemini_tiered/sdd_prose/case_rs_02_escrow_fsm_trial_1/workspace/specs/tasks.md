# Tasks: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Crate Setup & Public Domain Types

- [ ] 1.1 Verify/configure `Cargo.toml` for package `escrow_rs` targeting Rust `2024` edition with zero runtime dependencies.
- [ ] 1.2 Define public domain types in `src/lib.rs` matching `spec.md` verbatim: `EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, and `EscrowError`, with all required derives (`Debug`, `Clone`, `Copy` where specified, `PartialEq`, `Eq`).
- [ ] 1.3 Implement `std::fmt::Display` and `std::error::Error` for `EscrowError` with clear, descriptive messages for all five variants (`InvalidPrincipal`, `InvalidAmount`, `EscrowClosed`, `InvalidStateTransition`, `ArithmeticOverflow`).

## 2. Core Escrow State Machine (`src/lib.rs`)

- [ ] 2.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` rejecting `principal_cents <= 0` with `EscrowError::InvalidPrincipal` (REQ-1.1) and initializing a `Funded` ledger with `held_cents == principal_cents`, zero `released_cents`/`refunded_cents`, and empty `applied_event_ids` (REQ-1.2).
- [ ] 2.2 Implement private helper `with_state_and_event` to construct an immutable next `EscrowLedger` with updated `EscrowState` and appended `event_id` while preserving cent balances.
- [ ] 2.3 Implement private helper `apply_payout` for `(Funded, Release | Refund)` enforcing `1 <= amount_cents <= held_cents` (REQ-5.2), using checked integer arithmetic (`checked_sub`, `checked_add`) returning `EscrowError::ArithmeticOverflow` on overflow (REQ-6.1, REQ-6.2), and transitioning to `EscrowState::Closed` if and only if `new_held == 0` (REQ-5.5).
- [ ] 2.4 Implement `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` following strict validation precedence: duplicate `event_id` idempotency check first (REQ-2.1), followed by an exhaustive `match (ledger.state, event.action)` covering `Closed` rejection (REQ-3.1), `Freeze`/`Unfreeze` zero-amount checks and state transitions (REQ-4.1–REQ-4.5), and `Release`/`Refund` payouts (REQ-5.1–REQ-5.5).
- [ ] 2.5 Audit `src/lib.rs` to verify strict immutability, zero floating-point types, exact cent conservation, and zero occurrences of `unwrap()`, `expect()`, or `panic!` (REQ-6.1–REQ-6.3).

## 3. Integration Test Suite (`tests/escrow_test.rs`)

- [ ] 3.1 Add tests for `open_escrow` verifying valid positive principals (`1`, `10_000`, `i64::MAX`) and rejection of non-positive principals (`0`, `-1`, `-500`, `i64::MIN`) with `EscrowError::InvalidPrincipal` (REQ-1).
- [ ] 3.2 Add tests for partial and full `Release` and `Refund` payouts verifying exact cent conservation, immutability of input ledgers, event history ordering, and automatic closure only when `held_cents == 0` (REQ-5.3–REQ-5.5, REQ-6.1).
- [ ] 3.3 Add tests for out-of-bounds payout amounts (`0`, negative, and `held_cents + 1`) returning `EscrowError::InvalidAmount` for both `Release` and `Refund` (REQ-5.2).
- [ ] 3.4 Add tests for `Freeze` and `Unfreeze` transitions verifying payouts are blocked while `Frozen`, resumed after `Unfreeze`, non-zero amounts fail with `EscrowError::InvalidAmount`, and illegal transitions (`Freeze` while `Frozen`, `Unfreeze` while `Funded`, `Release`/`Refund` while `Frozen`) fail with `EscrowError::InvalidStateTransition` (REQ-4, REQ-5.1).
- [ ] 3.5 Add tests for `Closed` state rejecting any unseen `Release`, `Refund`, `Freeze`, or `Unfreeze` event with `EscrowError::EscrowClosed` (REQ-3.1).
- [ ] 3.6 Add tests for event idempotency verifying duplicate `event_id` replays return `Ok(ledger.clone())` unchanged in `Funded`, `Frozen`, and `Closed` states without duplicating entries in `applied_event_ids` (REQ-2.1).
- [ ] 3.7 Add tests for `i64` checked arithmetic overflow (`released_cents = i64::MAX` / `refunded_cents = i64::MAX` with positive `held_cents`) returning `EscrowError::ArithmeticOverflow` (REQ-6.2), and verify `Display` and `std::error::Error` on all `EscrowError` variants.

## 4. Verification & Completion

- [ ] 4.1 Run `cargo test` and confirm all tests in `tests/escrow_test.rs` pass cleanly with zero warnings.
- [ ] 4.2 Update all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.

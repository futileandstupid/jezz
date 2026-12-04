# Tasks: `escrow_rs` Escrow Ledger Crate

## Phase 1: Crate Setup & Public API Definitions

- [x] 1.1 Create `Cargo.toml` configuring the `escrow_rs` library crate with `edition = "2024"` and zero external runtime dependencies.
- [x] 1.2 Define `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), `EscrowEvent` (`event_id`, `action`, `amount_cents`), and `EscrowLedger` (`principal_cents`, `held_cents`, `released_cents`, `refunded_cents`, `state`, `applied_event_ids`) in `src/lib.rs` with required `#[derive(...)]` traits.
- [x] 1.3 Define `EscrowError` (`InvalidPrincipal(i64)`, `LedgerClosed`, `InvalidStateTransition { state: EscrowState, action: ActionKind }`, `InvalidAmount(i64)`, `ArithmeticOverflow`) in `src/lib.rs` and implement `std::fmt::Display` and `std::error::Error`.

## Phase 2: Core Ledger Logic (`src/lib.rs`)

- [x] 2.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` enforcing `principal_cents > 0` (`REQ-1`, `REQ-2`) and initializing `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, `state == EscrowState::Funded`, and an empty `applied_event_ids`.
- [x] 2.2 Implement idempotency and closed-state guards at the start of `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` so duplicate `event_id`s return `Ok(ledger.clone())` in any state (`REQ-3`) and non-duplicate events on `EscrowState::Closed` return `Err(EscrowError::LedgerClosed)` (`REQ-4`).
- [x] 2.3 Implement control event handling in `apply_escrow_event` for `ActionKind::Freeze` and `ActionKind::Unfreeze`, validating `event.amount_cents == 0` (`REQ-5`), enforcing `Funded -> Frozen` (`REQ-6`) and `Frozen -> Funded` (`REQ-7`) transitions, rejecting invalid state transitions (`REQ-8`), and appending `event.event_id` to `applied_event_ids`.
- [x] 2.4 Implement payout event handling in `apply_escrow_event` for `ActionKind::Release` and `ActionKind::Refund`, enforcing `ledger.state == EscrowState::Funded` (`REQ-9`), validating `1 <= event.amount_cents <= ledger.held_cents` (`REQ-10`), updating balances using `checked_sub` and `checked_add` (`REQ-12`), auto-closing to `EscrowState::Closed` iff `new_held == 0` (`REQ-11`), and preserving `held_cents + released_cents + refunded_cents == principal_cents`.

## Phase 3: Integration Tests (`tests/escrow_test.rs`)

- [x] 3.1 Add integration tests in `tests/escrow_test.rs` for `open_escrow` covering positive principals (`REQ-1`) and invalid non-positive principals (`0`, `-1`, `-500`, `i64::MIN`) (`REQ-2`).
- [x] 3.2 Add integration tests for partial and full `Release` and `Refund` flows verifying cent conservation, `applied_event_ids` tracking, and automatic transition to `EscrowState::Closed` when `held_cents` reaches `0` (`REQ-11`).
- [x] 3.3 Add integration tests for `Freeze` and `Unfreeze` lifecycle transitions, non-zero amount rejections (`REQ-5`), invalid state transitions (`Freeze` while `Frozen`, `Unfreeze` while `Funded`) (`REQ-8`), and blocking `Release`/`Refund` while `Frozen` (`REQ-9`).
- [x] 3.4 Add integration tests for payout amount bounds (`0`, negative, and `> held_cents`) (`REQ-10`), idempotent duplicate `event_id` handling across `Funded`, `Frozen`, and `Closed` states (`REQ-3`), and rejection of new events on a `Closed` ledger (`REQ-4`).
- [x] 3.5 Add integration tests for `i64::MAX` principal and large checked arithmetic operations verifying overflow safety without panics (`REQ-12`).

## Phase 4: Verification

- [x] 4.1 Run `cargo test` and verify all integration tests in `tests/escrow_test.rs` pass.
- [x] 4.2 Audit `src/lib.rs` to confirm zero occurrences of `unwrap()`, `expect()`, or `panic!` (`REQ-12`).

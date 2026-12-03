# Tasks: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Crate Setup & Public API Types

- [x] 1.1 Configure `Cargo.toml` for the `escrow_rs` library crate targeting Rust `edition = "2024"` with zero external dependencies.
- [x] 1.2 Define the public domain types in `src/lib.rs` matching `spec.md` verbatim: `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), `EscrowEvent`, and `EscrowLedger` with the required `#[derive(...)]` traits.
- [x] 1.3 Define `EscrowError` in `src/lib.rs` with all six variants (`InvalidPrincipal`, `EscrowClosed`, `InvalidStateForAction`, `NonZeroAmountForStateAction`, `InvalidPayoutAmount`, `ArithmeticOverflow`) and implement `std::fmt::Display` and `std::error::Error`.

## 2. Core Ledger Implementation (`src/lib.rs`)

- [x] 2.1 Implement `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` enforcing `principal_cents > 0` (REQ-OPEN-01, REQ-OPEN-02).
- [x] 2.2 Implement internal helper `append_event_id(existing: &[String], event_id: &str) -> Vec<String>` to build the next immutable `applied_event_ids` vector without mutating the input ledger (REQ-IDEM-02).
- [x] 2.3 Implement internal helper `apply_state_action(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` enforcing `amount_cents == 0` and valid `Funded <-> Frozen` transitions (REQ-FREEZE-01 through REQ-FREEZE-05).
- [x] 2.4 Implement internal helper `apply_payout_action(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` enforcing `Funded` state, `1..=held_cents` bounds, checked `i64` arithmetic (`checked_sub`/`checked_add` returning `EscrowError::ArithmeticOverflow`), cent conservation, and auto-transition to `Closed` when `new_held == 0` (REQ-PAY-01 through REQ-PAY-04, REQ-INV-01).
- [x] 2.5 Implement `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` with strict precedence: duplicate `event_id` idempotency check first across all states (REQ-IDEM-01), `Closed` state guard second (REQ-CLOSED-01), then action dispatch.

## 3. Integration Tests (`tests/escrow_test.rs`)

- [x] 3.1 Add tests for `open_escrow`: valid positive principals (`1`, `10_000`, `i64::MAX`) initialize `Funded` ledgers with exact cent conservation, and non-positive principals (`0`, `-1`, `-500`, `i64::MIN`) return `EscrowError::InvalidPrincipal`.
- [x] 3.2 Add tests for partial and full `Release` and `Refund` payouts verifying exact cent conservation (`held_cents + released_cents + refunded_cents == principal_cents`), input ledger immutability, `Funded` retention when `held_cents > 0`, and auto-transition to `Closed` when `held_cents == 0`.
- [x] 3.3 Add tests for payout bound rejections (`amount_cents == 0`, negative amounts, and `amount_cents > held_cents`) returning `EscrowError::InvalidPayoutAmount`.
- [x] 3.4 Add tests for `Freeze` and `Unfreeze` lifecycle: `Funded -> Frozen -> Funded`, blocking `Release`/`Refund` while `Frozen`, rejecting double-`Freeze` and `Funded`+`Unfreeze` with `InvalidStateForAction`, and rejecting non-zero `amount_cents` with `NonZeroAmountForStateAction`.
- [x] 3.5 Add tests verifying `Closed` escrows reject all four `ActionKind` variants for unseen `event_id`s with `EscrowError::EscrowClosed`.
- [x] 3.6 Add tests verifying idempotent replay of an already-applied `event_id` returns `Ok(ledger.clone())` unchanged in `Funded`, `Frozen`, and `Closed` states.
- [x] 3.7 Add tests for checked arithmetic overflow protection (synthetic ledger causing `released_cents` or `refunded_cents` overflow returns `EscrowError::ArithmeticOverflow`) and `Display` / `std::error::Error` compliance on all `EscrowError` variants.

## 4. Verification & Governance Audit

- [x] 4.1 Audit `src/lib.rs` to verify zero occurrences of `unwrap()`, `expect()`, `panic!`, `unreachable!`, or floating-point types/operations (REQ-INV-01, REQ-INV-02).
- [x] 4.2 Run `cargo test` and verify all integration tests pass cleanly with zero compiler warnings.

# Tasks: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Crate Setup & Public Domain Types

- [x] 1.1 Create `Cargo.toml` defining the library crate `escrow_rs` with `edition = "2024"` and zero external dependencies.
- [x] 1.2 Define the exact public types in `src/lib.rs` with required derives (`Debug`, `Clone`, `Copy` where specified, `PartialEq`, `Eq`): `EscrowState` (`Funded`, `Frozen`, `Closed`), `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`), `EscrowEvent` (`event_id: String`, `action: ActionKind`, `amount_cents: i64`), `EscrowLedger` (`principal_cents: i64`, `held_cents: i64`, `released_cents: i64`, `refunded_cents: i64`, `state: EscrowState`, `applied_event_ids: Vec<String>`), and `EscrowError` (`InvalidPrincipal { principal_cents: i64 }`, `EscrowClosed`, `InvalidStateTransition { state: EscrowState, action: ActionKind }`, `InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 }`, `ArithmeticOverflow`).
- [x] 1.3 Implement `std::fmt::Display` and `std::error::Error` for `EscrowError` in `src/lib.rs`, producing descriptive messages for all five variants.

## 2. Core Pure-Functional Ledger Logic

- [x] 2.1 Implement `pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs`: reject `principal_cents <= 0` with `EscrowError::InvalidPrincipal { principal_cents }` (REQ-1.2), and initialize `EscrowLedger` in `EscrowState::Funded` with `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`, and empty `applied_event_ids` (REQ-1.1, REQ-6.1).
- [x] 2.2 Implement private pure helpers in `src/lib.rs` without `unwrap()`, `expect()`, `panic!`, `unreachable!`, or floating-point types:
  - `append_event_id(existing: &[String], event_id: &str) -> Vec<String>` to copy existing IDs and append the new `event_id`.
  - `apply_hold_transition(ledger: &EscrowLedger, event: &EscrowEvent, next_state: EscrowState) -> Result<EscrowLedger, EscrowError>` enforcing `event.amount_cents == 0` (REQ-4.1) and preserving all cent balances (REQ-4.2, REQ-4.4).
  - `apply_payout(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` validating `1 <= event.amount_cents <= ledger.held_cents` (REQ-5.2), updating balances with `checked_sub` and `checked_add` returning `EscrowError::ArithmeticOverflow` on overflow/underflow (REQ-6.2), and setting `next.state = EscrowState::Closed` iff `next_held == 0` (REQ-5.3, REQ-5.4).
- [x] 2.3 Implement `pub fn apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` in `src/lib.rs` following exact precedence: (1) return `Ok(ledger.clone())` immediately if `event.event_id` is in `ledger.applied_event_ids` regardless of state or fields (REQ-2.1); (2) dispatch exhaustively on `(ledger.state, event.action)` returning `EscrowError::EscrowClosed` for `Closed` (REQ-3.1), delegating valid `Freeze`/`Unfreeze`/`Release`/`Refund` transitions, and returning `EscrowError::InvalidStateTransition { state, action }` for disallowed state-action pairs (REQ-4.3, REQ-4.5, REQ-5.1).

## 3. Integration Test Suite (`tests/escrow_test.rs`)

- [x] 3.1 Write `#[test]` cases in `tests/escrow_test.rs` for `open_escrow` (REQ-1): verify positive principal creates a `Funded` ledger with conserved balances and empty `applied_event_ids`, and verify `0`, `-500`, and `i64::MIN` return `Err(EscrowError::InvalidPrincipal { .. })`.
- [x] 3.2 Write `#[test]` cases in `tests/escrow_test.rs` for `Release` and `Refund` payouts (REQ-5, REQ-6): verify partial release keeps `Funded`, mixed partial release + remaining refund transitions to `Closed` with `held_cents == 0`, full single-step release and full single-step refund transition to `Closed`, exact cent conservation holds at every step, and amounts `0`, `-100`, and `held_cents + 1` return `Err(EscrowError::InvalidAmount { .. })`.
- [x] 3.3 Write `#[test]` cases in `tests/escrow_test.rs` for `Freeze` and `Unfreeze` (REQ-4): verify `Freeze` (`amount_cents == 0`) transitions `Funded -> Frozen` and blocks `Release`/`Refund` with `InvalidStateTransition`, `Unfreeze` (`amount_cents == 0`) transitions `Frozen -> Funded` and re-enables payouts, non-zero amounts (`1`, `-1`) fail with `InvalidAmount`, and double `Freeze` or `Unfreeze` while `Funded` fail with `InvalidStateTransition`.
- [x] 3.4 Write `#[test]` cases in `tests/escrow_test.rs` for idempotent replay (REQ-2): verify replaying an already-applied `event_id` returns `Ok(ledger.clone())` unchanged in `Funded`, `Frozen`, and `Closed` states, including when replayed with a different `ActionKind` or invalid `amount_cents`.
- [x] 3.5 Write `#[test]` cases in `tests/escrow_test.rs` for terminal `Closed` immutability (REQ-3): verify every `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`) with a new `event_id` on a `Closed` ledger returns `Err(EscrowError::EscrowClosed)`.
- [x] 3.6 Write `#[test]` cases in `tests/escrow_test.rs` for checked arithmetic overflow, pure-functional immutability, and error traits (REQ-6): verify manually constructed ledgers with `released_cents == i64::MAX` or `refunded_cents == i64::MAX` return `Err(EscrowError::ArithmeticOverflow)`, verify caller `&EscrowLedger` is untouched after `Ok` and `Err`, and verify `Display` and `std::error::Error` for every `EscrowError` variant.

## 4. Verification & Governance Check

- [x] 4.1 Audit `src/lib.rs` against `spec.md` and the constitution: confirm Rust 2024 edition, exact public API names/signatures, zero `unwrap()`/`expect()`/`panic!`/`unreachable!`, and zero floating-point arithmetic.
- [x] 4.2 Run `cargo test` to verify clean compilation without warnings and confirm all `tests/escrow_test.rs` integration tests pass.

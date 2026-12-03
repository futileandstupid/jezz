# Architecture & Design: `escrow_rs` Escrow Ledger Crate

## 1. Overview & Crate Architecture

`escrow_rs` is a zero-dependency Rust 2024 edition library crate implementing a pure, immutable, exact-integer escrow ledger state machine. Every state transition returns a new `EscrowLedger` value wrapped in `Result<EscrowLedger, EscrowError>`, preserving referential transparency and strict cent conservation without floating-point arithmetic or panics.

### Repository & Module Layout

```text
escrow_rs/
├── Cargo.toml            # Crate manifest (edition = "2024", no runtime dependencies)
├── src/
│   └── lib.rs            # All public types, error definitions, Display/Error impls, and state machine functions
└── tests/
    └── escrow_test.rs    # Integration test suite covering REQ-01 through REQ-16
```

### Design Principles
- **Single Cohesive Root Module (`src/lib.rs`):** All public types and functions are defined and exported directly at the crate root as required by `spec.md`, avoiding unnecessary module indirection.
- **Pure Functional Immutability:** `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and returns a freshly constructed `EscrowLedger`, guaranteeing the caller's input ledger is never partially mutated on error.
- **Zero Panics & Exact Integer Math:** All cent mutations use `i64::checked_sub` and `i64::checked_add`. No `f32`/`f64`, `unwrap()`, `expect()`, or `panic!()` appear anywhere in `src/lib.rs`.
- **Table-Driven State Dispatch:** Transitions are dispatched via a concise `(EscrowState, ActionKind)` tuple `match` rather than nested `if/else` chains.

---

## 2. Public API & Type Definitions

All items below are exported from `src/lib.rs` with exact signatures matching `spec.md`:

```rust
use std::error::Error;
use std::fmt;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ActionKind {
    Release,
    Refund,
    Freeze,
    Unfreeze,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowEvent {
    pub event_id: String,
    pub action: ActionKind,
    pub amount_cents: i64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EscrowLedger {
    pub principal_cents: i64,
    pub held_cents: i64,
    pub released_cents: i64,
    pub refunded_cents: i64,
    pub state: EscrowState,
    pub applied_event_ids: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    /// `open_escrow` received a principal <= 0.
    InvalidPrincipal { principal_cents: i64 },
    /// A new event was submitted against a `Closed` ledger.
    EscrowClosed,
    /// The requested action is not permitted in the current ledger state.
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    /// `Freeze` or `Unfreeze` was submitted with `amount_cents != 0`.
    NonZeroControlAmount {
        action: ActionKind,
        amount_cents: i64,
    },
    /// `Release` or `Refund` was submitted with `amount_cents < 1` or `amount_cents > held_cents`.
    InvalidPayoutAmount {
        amount_cents: i64,
        held_cents: i64,
    },
    /// Checked `i64` arithmetic overflowed or underflowed.
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

### Error Trait Implementations
- `impl fmt::Display for EscrowError`: Formats a clear, human-readable diagnostic message for every variant, including offending values (`principal_cents`, `state`, `action`, `amount_cents`, `held_cents`).
- `impl Error for EscrowError {}`: Enables idiomatic propagation with `?` and integration with standard Rust error handlers.

---

## 3. State Machine & Transition Matrix

Every call to `apply_escrow_event(ledger, event)` evaluates idempotency first, then applies the state transition table below for unseen `event_id`s.

### Transition Table (Unseen `event_id`)

| Current State | `ActionKind` | Guard Condition | Resulting State | Balance Delta | Error on Guard Failure |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `Closed` | Any | — | — | — | `EscrowError::EscrowClosed` |
| `Funded` | `Freeze` | `amount_cents == 0` | `Frozen` | Unchanged | `EscrowError::NonZeroControlAmount` |
| `Frozen` | `Unfreeze` | `amount_cents == 0` | `Funded` | Unchanged | `EscrowError::NonZeroControlAmount` |
| `Funded` | `Release` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `held -= amt`, `released += amt` | `EscrowError::InvalidPayoutAmount` |
| `Funded` | `Refund` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `held -= amt`, `refunded += amt` | `EscrowError::InvalidPayoutAmount` |
| `Frozen` | `Freeze` | — | — | — | `EscrowError::InvalidStateTransition` |
| `Funded` | `Unfreeze` | — | — | — | `EscrowError::InvalidStateTransition` |
| `Frozen` | `Release` | — | — | — | `EscrowError::InvalidStateTransition` |
| `Frozen` | `Refund` | — | — | — | `EscrowError::InvalidStateTransition` |

### Lifecycle Flow

```text
open_escrow(principal > 0)
          │
          ▼
      ┌────────┐   Freeze (amt == 0)    ┌────────┐
      │ Funded │ ─────────────────────► │ Frozen │
      │        │ ◄───────────────────── │        │
      └────────┘  Unfreeze (amt == 0)   └────────┘
       │      ▲
       │      │ Release/Refund (1 <= amt < held)
       │      └──────────────────────────┐
       │                                 │
       │ Release/Refund (amt == held)    │
       ▼
  ┌────────┐
  │ Closed │  (terminal; duplicate event_ids still return Ok(ledger.clone()))
  └────────┘
```

---

## 4. Algorithms & Validation Precedence

### 4.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`
1. **Validate Principal (REQ-01, REQ-02):**
   - If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
2. **Initialize Ledger:**
   - Return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })`.

### 4.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`
1. **Idempotency Check — Highest Precedence (REQ-03):**
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If found, immediately return `Ok(ledger.clone())`. This runs *before* the closed-state check and action validation so duplicate deliveries succeed identically in `Funded`, `Frozen`, and `Closed` states.
2. **Closed-State Enforcement (REQ-04):**
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::EscrowClosed)`.
3. **State + Action Dispatch (REQ-05 through REQ-13):**
   - Match on `(&ledger.state, &event.action)`:
     - `(EscrowState::Funded, ActionKind::Freeze)`:
       - Validate `event.amount_cents == 0`; otherwise return `Err(EscrowError::NonZeroControlAmount { action: event.action.clone(), amount_cents: event.amount_cents })`.
       - Delegate to private helper `with_state_and_event(ledger, EscrowState::Frozen, &event.event_id)`.
     - `(EscrowState::Frozen, ActionKind::Unfreeze)`:
       - Validate `event.amount_cents == 0`; otherwise return `Err(EscrowError::NonZeroControlAmount { action: event.action.clone(), amount_cents: event.amount_cents })`.
       - Delegate to private helper `with_state_and_event(ledger, EscrowState::Funded, &event.event_id)`.
     - `(EscrowState::Funded, ActionKind::Release)`:
       - Delegate to private helper `apply_payout(ledger, event, PayoutTarget::Release)`.
     - `(EscrowState::Funded, ActionKind::Refund)`:
       - Delegate to private helper `apply_payout(ledger, event, PayoutTarget::Refund)`.
     - All remaining `(state, action)` pairs (`(Frozen, Freeze)`, `(Funded, Unfreeze)`, `(Frozen, Release)`, `(Frozen, Refund)`):
       - Return `Err(EscrowError::InvalidStateTransition { state: ledger.state.clone(), action: event.action.clone() })`.

### 4.3 Internal Helpers
To keep `apply_escrow_event` concise and avoid duplicating payout logic:

- **`apply_payout(ledger: &EscrowLedger, event: &EscrowEvent, is_release: bool) -> Result<EscrowLedger, EscrowError>`:**
  1. Guard `if event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, returning `Err(EscrowError::InvalidPayoutAmount { amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
  2. Compute `let new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`.
  3. Compute `(new_released, new_refunded)`:
     - For `Release`: `(ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?, ledger.refunded_cents)`.
     - For `Refund`: `(ledger.released_cents, ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?)`.
  4. Compute `let next_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded };`.
  5. Clone `ledger.applied_event_ids` and append `event.event_id.clone()`.
  6. Return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: new_held, released_cents: new_released, refunded_cents: new_refunded, state: next_state, applied_event_ids })`.

- **`with_state_and_event(ledger: &EscrowLedger, next_state: EscrowState, event_id: &str) -> EscrowLedger`:**
  - Clones `ledger`, sets `state = next_state`, pushes `event_id.to_owned()` onto `applied_event_ids`, and returns it.

---

## 5. Accounting Invariants & Safety Analysis

By induction over `open_escrow` and `apply_escrow_event` (REQ-14):

1. **Base Case (`open_escrow`):**
   - Requires `principal_cents > 0`.
   - `held_cents = principal_cents > 0`, `released_cents = 0`, `refunded_cents = 0`, `state = Funded`.
   - Conservation holds: `held + released + refunded = principal + 0 + 0 = principal`.
   - Closure equivalence holds: `(Funded == Closed) == (principal == 0)` (`false == false`).
2. **Inductive Step (`apply_escrow_event`):**
   - **Duplicate `event_id`:** Returns `ledger.clone()`; all invariants trivially preserved.
   - **`Freeze` / `Unfreeze`:** Only toggles `Funded <-> Frozen`; balances are unchanged and `held_cents > 0` remains true, so `state != Closed` remains equivalent to `held_cents > 0`.
   - **`Release` / `Refund`:** `1 <= amount <= held_cents` guarantees `0 <= new_held < held_cents`, `new_released >= 0`, `new_refunded >= 0`, and `(held - amount) + (released + amount) + refunded == principal` (or symmetrically for `refunded`). `next_state` is set to `Closed` iff `new_held == 0`.
3. **Overflow Containment:**
   - Using `checked_sub` and `checked_add` guarantees no wrapping or debug-mode panic even if a caller manually constructs an `EscrowLedger` with extreme `i64::MAX` values and passes it to `apply_escrow_event`.
4. **Complexity:**
   - Time: `O(n)` per `apply_escrow_event` where `n = ledger.applied_event_ids.len()` (linear scan for idempotency check + `Vec` clone). Space: `O(n)` for the returned immutable snapshot.

---

## 6. Verification & Integration Test Plan (`tests/escrow_test.rs`)

The integration test suite in `tests/escrow_test.rs` will exercise the crate strictly through its public API (`escrow_rs::*`) and include a shared `assert_invariants(&EscrowLedger)` helper verifying REQ-14 after every valid transition.

| Test Case | Requirements Covered | Verification Target |
| :--- | :--- | :--- |
| `open_escrow_valid_positive_principal` | REQ-01, REQ-14 | Positive principal initializes `Funded`, `held == principal`, zeroed payouts, empty `applied_event_ids` |
| `open_escrow_rejects_zero_and_negative` | REQ-02 | `0`, `-1`, `i64::MIN` return `Err(EscrowError::InvalidPrincipal { .. })` |
| `partial_release_keeps_funded` | REQ-12, REQ-14 | Partial release updates `held_cents` and `released_cents`, stays `Funded`, records `event_id` |
| `mixed_release_and_final_refund_closes_escrow` | REQ-12, REQ-13, REQ-14 | Sequential `Release` + `Refund` exhausting `held_cents` transitions to `Closed` and conserves cents |
| `full_single_release_and_full_single_refund_close_escrow` | REQ-12, REQ-13, REQ-14 | Single full `Release` or single full `Refund` transitions directly from `Funded` to `Closed` |
| `freeze_blocks_payouts_until_unfreeze` | REQ-06, REQ-08, REQ-10 | `Freeze` -> `Frozen`, `Release`/`Refund` rejected while `Frozen`, `Unfreeze` -> `Funded`, payout succeeds |
| `freeze_and_unfreeze_invalid_state_transitions` | REQ-07, REQ-09 | `Freeze` while `Frozen` and `Unfreeze` while `Funded` return `Err(EscrowError::InvalidStateTransition { .. })` |
| `freeze_and_unfreeze_reject_nonzero_amount` | REQ-05 | `amount_cents` of `1`, `100`, `-1` rejected with `Err(EscrowError::NonZeroControlAmount { .. })` |
| `release_and_refund_reject_out_of_range_amounts` | REQ-11 | `amount_cents` of `0`, `-10`, `held_cents + 1` rejected with `Err(EscrowError::InvalidPayoutAmount { .. })` |
| `duplicate_event_id_is_idempotent_in_all_states` | REQ-03 | Replaying an applied `event_id` in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` |
| `closed_escrow_rejects_any_new_event` | REQ-04, REQ-10 | Unseen `Release`, `Refund`, `Freeze`, `Unfreeze` on `Closed` ledger return `Err(EscrowError::EscrowClosed)` |
| `error_display_and_std_error_trait` | US-5, REQ-15 | Verifies `Display` produces non-empty messages and `EscrowError` implements `std::error::Error` |

# Design Document: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Crate & Module Architecture

`escrow_rs` is a zero-dependency Rust library crate targeting the **Rust 2024 edition**. All domain logic is pure, deterministic, and side-effect-free.

### File Layout

```
escrow_rs/
├── Cargo.toml            # Crate manifest (name = "escrow_rs", edition = "2024", no external deps)
├── src/
│   └── lib.rs            # Public domain types, EscrowError, open_escrow, apply_escrow_event, private helpers
└── tests/
    └── escrow_test.rs    # Integration test suite covering REQ-1 through REQ-6 and edge cases
```

### Architectural Principles
- **Single Cohesive Module (`src/lib.rs`)**: The domain surface consists of five public types and two pure functions. Keeping all definitions in `src/lib.rs` preserves exact crate-root paths (`escrow_rs::*`) without unnecessary submodule fragmentation.
- **Pure Functional Core**: `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and returns a newly constructed `EscrowLedger` on `Ok`, leaving the caller's input untouched on both `Ok` and `Err`.
- **Zero Panics in Library Code**: No `unwrap()`, `expect()`, `panic!`, `unreachable!`, or unchecked arithmetic operators (`+`, `-`) on monetary fields appear in `src/lib.rs`. All fallible paths return `Result<EscrowLedger, EscrowError>`.
- **Exact Integer Arithmetic**: All cent balances are `i64`. Floating-point types (`f32`, `f64`) are never used. Balance updates use `i64::checked_sub` and `i64::checked_add`.

---

## 2. Exact Public API Definitions

All public items are exported directly from `src/lib.rs` with the exact names, derives, fields, and signatures mandated by `spec.md`:

```rust
use std::error::Error;
use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EscrowState {
    Funded,
    Frozen,
    Closed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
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
    InvalidPrincipal { principal_cents: i64 },
    EscrowClosed,
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

### Trait Implementations on `EscrowError`

`EscrowError` implements `std::fmt::Display` and `std::error::Error`:

```rust
impl fmt::Display for EscrowError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidPrincipal { principal_cents } => {
                write!(f, "invalid principal: {principal_cents} cents (must be > 0)")
            }
            Self::EscrowClosed => write!(f, "escrow is closed and cannot accept new events"),
            Self::InvalidStateTransition { state, action } => {
                write!(f, "invalid transition: cannot apply {action:?} in state {state:?}")
            }
            Self::InvalidAmount {
                action,
                amount_cents,
                held_cents,
            } => write!(
                f,
                "invalid amount {amount_cents} cents for {action:?} with {held_cents} cents held"
            ),
            Self::ArithmeticOverflow => write!(f, "checked integer arithmetic overflow"),
        }
    }
}

impl Error for EscrowError {}
```

---

## 3. State Machine & Transition Table

For any **non-duplicate** `event.event_id`, transitions are governed by an exhaustive `(EscrowState, ActionKind)` dispatch table:

| Current `state` | `action` | Amount Constraint | Next `state` | Balance Change | Error on Violation |
|---|---|---|---|---|---|
| `Closed` | Any | N/A | — | None | `EscrowError::EscrowClosed` |
| `Funded` | `Freeze` | `amount_cents == 0` | `Frozen` | Unchanged | `EscrowError::InvalidAmount` |
| `Funded` | `Unfreeze` | N/A | — | None | `EscrowError::InvalidStateTransition` |
| `Funded` | `Release` | `1 <= amount_cents <= held_cents` | `Closed` if `next_held == 0` else `Funded` | `held -= amt`, `released += amt` | `InvalidAmount` / `ArithmeticOverflow` |
| `Funded` | `Refund` | `1 <= amount_cents <= held_cents` | `Closed` if `next_held == 0` else `Funded` | `held -= amt`, `refunded += amt` | `InvalidAmount` / `ArithmeticOverflow` |
| `Frozen` | `Unfreeze` | `amount_cents == 0` | `Funded` | Unchanged | `EscrowError::InvalidAmount` |
| `Frozen` | `Freeze` | N/A | — | None | `EscrowError::InvalidStateTransition` |
| `Frozen` | `Release` | N/A | — | None | `EscrowError::InvalidStateTransition` |
| `Frozen` | `Refund` | N/A | — | None | `EscrowError::InvalidStateTransition` |

### State Lifecycle

```
open_escrow(principal > 0)
          │
          ▼
     ┌─────────┐  Freeze (amt == 0)   ┌────────┐
     │ Funded  │ ───────────────────► │ Frozen │
     │         │ ◄─────────────────── │        │
     └────┬────┘  Unfreeze (amt == 0) └────────┘
          │
          │ Release / Refund (1 <= amt <= held)
          │   • next_held > 0  ──► Funded
          │   • next_held == 0 ──► Closed (terminal)
          ▼
     ┌─────────┐
     │ Closed  │  (rejects all unseen event_ids; replays return Ok unchanged)
     └─────────┘
```

---

## 4. Algorithms

### 4.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`

1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })` (REQ-1.2).
2. Return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })` (REQ-1.1).

**Complexity**: $O(1)$ time, $O(1)$ space.

### 4.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

1. **Idempotency Short-Circuit (REQ-2.1)**:
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If found, immediately return `Ok(ledger.clone())` without inspecting `ledger.state`, `event.action`, or `event.amount_cents`.
2. **State & Action Table Dispatch (REQ-3.1, REQ-4.1–4.5, REQ-5.1–5.4)**:
   - Match on `(ledger.state, event.action)`:
     - `(EscrowState::Closed, _)` $\rightarrow$ `Err(EscrowError::EscrowClosed)`.
     - `(EscrowState::Funded, ActionKind::Freeze)` $\rightarrow$ delegate to `apply_hold_transition(ledger, event, EscrowState::Frozen)`.
     - `(EscrowState::Frozen, ActionKind::Unfreeze)` $\rightarrow$ delegate to `apply_hold_transition(ledger, event, EscrowState::Funded)`.
     - `(EscrowState::Funded, ActionKind::Release)` $\rightarrow$ delegate to `apply_payout(ledger, event)`.
     - `(EscrowState::Funded, ActionKind::Refund)` $\rightarrow$ delegate to `apply_payout(ledger, event)`.
     - `(EscrowState::Funded, ActionKind::Unfreeze) | (EscrowState::Frozen, ActionKind::Freeze | ActionKind::Release | ActionKind::Refund)` $\rightarrow$ `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`.

**Complexity**: $O(n)$ time and space in `n = ledger.applied_event_ids.len()` (linear scan for duplicate check + cloning `applied_event_ids` for pure functional immutability).

### 4.3 Private Helpers

To keep `apply_escrow_event` concise and avoid duplicated logic:

- **`append_event_id(existing: &[String], event_id: &str) -> Vec<String>`**:
  - Allocates a `Vec` with capacity `existing.len().saturating_add(1)`, clones existing IDs, pushes `event_id.to_owned()`, and returns it.
- **`apply_hold_transition(ledger: &EscrowLedger, event: &EscrowEvent, next_state: EscrowState) -> Result<EscrowLedger, EscrowError>`**:
  - If `event.amount_cents != 0`, returns `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-4.1).
  - Returns `Ok(EscrowLedger { state: next_state, applied_event_ids: append_event_id(&ledger.applied_event_ids, &event.event_id), ..ledger.clone() })` (preserving all cent balances unchanged, REQ-4.2 / REQ-4.4).
- **`apply_payout(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`**:
  - Validates `event.amount_cents >= 1 && event.amount_cents <= ledger.held_cents`. On failure, returns `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-5.2).
  - Computes `next_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`.
  - Depending on `event.action`:
    - `ActionKind::Release`: computes `next_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`; `next_refunded = ledger.refunded_cents`.
    - `ActionKind::Refund`: computes `next_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`; `next_released = ledger.released_cents`.
    - Any other action (defensive exhaustiveness without `unreachable!`): returns `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`.
  - Computes `next_state = if next_held == 0 { EscrowState::Closed } else { EscrowState::Funded }` (REQ-5.3, REQ-5.4).
  - Returns `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: next_held, released_cents: next_released, refunded_cents: next_refunded, state: next_state, applied_event_ids: append_event_id(&ledger.applied_event_ids, &event.event_id) })`.

---

## 5. Error-Handling Behavior & Precedence

Evaluation precedence in `apply_escrow_event` is strictly ordered:

1. **Idempotency (`Ok`)**: Duplicate `event_id` always returns `Ok(ledger.clone())` regardless of state, action, or amount (REQ-2.1).
2. **Terminal State (`EscrowClosed`)**: Any unseen event on a `Closed` ledger returns `Err(EscrowError::EscrowClosed)` (REQ-3.1).
3. **State-Action Compatibility (`InvalidStateTransition`)**: Unseen actions disallowed in the current state (`Unfreeze` while `Funded`; `Freeze`, `Release`, `Refund` while `Frozen`) return `Err(EscrowError::InvalidStateTransition { state, action })` (REQ-4.3, REQ-4.5, REQ-5.1).
4. **Amount Validation (`InvalidAmount`)**:
   - `Freeze` / `Unfreeze`: `amount_cents != 0` $\rightarrow$ `Err(EscrowError::InvalidAmount { action, amount_cents, held_cents })` (REQ-4.1).
   - `Release` / `Refund`: `amount_cents < 1 || amount_cents > ledger.held_cents` $\rightarrow$ `Err(EscrowError::InvalidAmount { action, amount_cents, held_cents })` (REQ-5.2).
5. **Arithmetic Overflow (`ArithmeticOverflow`)**: Any `None` from `checked_sub` or `checked_add` (e.g., if a caller manually constructs a malformed `EscrowLedger` with `released_cents == i64::MAX`) returns `Err(EscrowError::ArithmeticOverflow)` instead of panicking or wrapping (REQ-6.2).

---

## 6. Invariant & Conservation Analysis

For every ledger produced by `open_escrow` and inductively transformed by `apply_escrow_event`:

- **Base Case (`open_escrow`)**: `principal_cents > 0`, `held_cents = principal_cents > 0`, `released_cents = 0`, `refunded_cents = 0`.
  - `held + released + refunded = principal + 0 + 0 = principal`.
  - All balances $\ge 0$.
- **Inductive Step (`apply_escrow_event`)**:
  - Duplicate replay / `Freeze` / `Unfreeze`: balances are unchanged; invariant holds.
  - `Release(a)` with $1 \le a \le \text{held}$: $\text{held}' = \text{held} - a \ge 0$, $\text{released}' = \text{released} + a > 0$, $\text{refunded}' = \text{refunded}$. Thus $\text{held}' + \text{released}' + \text{refunded}' = (\text{held} - a) + (\text{released} + a) + \text{refunded} = \text{principal}$.
  - `Refund(a)` with $1 \le a \le \text{held}$: symmetric to `Release(a)`; conservation holds.
  - Because $a \le \text{held}$ and $\text{held} + \text{released} + \text{refunded} = \text{principal} \le \text{i64::MAX}$, neither `checked_sub` nor `checked_add` can overflow on any reachable ledger. Checked arithmetic additionally defends against manually constructed out-of-invariant `EscrowLedger` structs.

---

## 7. Integration Test Plan (`tests/escrow_test.rs`)

Integration tests will exercise the public API exclusively via `escrow_rs::*`:

1. **Creation (`REQ-1`)**: Positive principal initializes `Funded` with full `held_cents` and empty `applied_event_ids`; `0`, `-1`, and `i64::MIN` return `Err(EscrowError::InvalidPrincipal { .. })`.
2. **Partial & Full Payouts (`REQ-5`, `REQ-6`)**:
   - Partial `Release` keeps state `Funded` and conserves cents.
   - Mixed partial `Release` + remaining `Refund` transitions to `Closed` with `held_cents == 0`.
   - Full single-step `Release` and full single-step `Refund` transition directly to `Closed`.
   - Out-of-range amounts (`0`, `-100`, `held_cents + 1`) return `Err(EscrowError::InvalidAmount { .. })`.
3. **Freeze & Unfreeze (`REQ-4`)**:
   - `Freeze` with `0` transitions `Funded -> Frozen`; `Release` and `Refund` while `Frozen` fail with `InvalidStateTransition`.
   - `Unfreeze` with `0` transitions `Frozen -> Funded`, allowing subsequent payouts to succeed.
   - Non-zero amounts (`1`, `-1`) on `Freeze`/`Unfreeze` fail with `InvalidAmount`.
   - Double `Freeze` (while `Frozen`) and `Unfreeze` (while `Funded`) fail with `InvalidStateTransition`.
4. **Idempotency (`REQ-2`)**:
   - Replaying an already-applied `event_id` in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` unchanged, even if the replayed event carries a different action or invalid amount.
5. **Closed Immutability (`REQ-3`)**:
   - Every `ActionKind` (`Release`, `Refund`, `Freeze`, `Unfreeze`) with a new `event_id` on a `Closed` ledger returns `Err(EscrowError::EscrowClosed)`.
6. **Overflow & Immutability Safety (`REQ-6`)**:
   - Manually constructed `EscrowLedger` with `released_cents = i64::MAX` / `refunded_cents = i64::MAX` and `held_cents = 10` returns `Err(EscrowError::ArithmeticOverflow)` on `Release`/`Refund`.
   - Original `EscrowLedger` passed by reference to `apply_escrow_event` remains unmodified after both `Ok` and `Err` outcomes.
   - `EscrowError` implements `Display` and `std::error::Error` with non-empty messages for every variant.

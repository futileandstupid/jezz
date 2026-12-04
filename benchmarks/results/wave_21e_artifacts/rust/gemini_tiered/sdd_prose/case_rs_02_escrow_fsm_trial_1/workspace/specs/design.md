# Design: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Architecture & Crate Layout

`escrow_rs` is a zero-dependency Rust (2024 edition) library crate implementing an immutable, deterministic, integer-cent escrow ledger state machine.

### Package & File Structure

```
escrow_rs/
├── Cargo.toml           # Crate manifest (name = "escrow_rs", edition = "2024", no runtime deps)
├── src/
│   └── lib.rs           # Cohesive public API: domain types, EscrowError, open_escrow, apply_escrow_event
└── tests/
    └── escrow_test.rs   # Integration test suite covering all EARS requirements and edge cases
```

### Architectural Principles
- **Single Cohesive Root Module**: Because the domain surface is compact and tightly coupled (state enum, action enum, event/ledger structs, error enum, and two pure transition functions), all library items live directly in `src/lib.rs` with private helper functions for clean separation of concerns.
- **Pure Functional State Transitions**: `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` immutably and returns a newly constructed `EscrowLedger` on success. Failed transitions never partially mutate state.
- **Zero Panic Policy**: No `unwrap()`, `expect()`, `panic!()`, `todo!()`, or unchecked integer arithmetic is permitted in `src/lib.rs`.
- **Exact Integer-Cent Conservation**: All monetary quantities use `i64` cents with checked arithmetic (`checked_sub`, `checked_add`). No `f32` or `f64` types are used anywhere.
- **Exhaustive State-Action Dispatch**: State machine transitions are dispatched via an exhaustive `match (ledger.state, event.action)` table so the Rust compiler statically enforces coverage of every `(EscrowState, ActionKind)` pair.

---

## 2. Exact Public API Definitions (`src/lib.rs`)

All public types, fields, derives, trait implementations, and functions match `spec.md` verbatim:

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
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
    EscrowClosed,
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

### Error Trait Implementations

`EscrowError` implements both `std::fmt::Display` and `std::error::Error`:
- `InvalidPrincipal { principal_cents }` -> describes that the principal must be strictly positive (`> 0`) and includes `principal_cents`.
- `InvalidAmount { action, amount_cents, held_cents }` -> describes the rejected amount for `action` alongside `held_cents`.
- `EscrowClosed` -> states that the escrow is closed and cannot accept new events.
- `InvalidStateTransition { state, action }` -> states that `action` is not valid in `state`.
- `ArithmeticOverflow` -> states that an integer cent calculation overflowed `i64`.

---

## 3. Algorithms & Validation Precedence

### 3.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`

1. **Validate Principal (REQ-1.1)**:
   - If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
2. **Initialize Ledger (REQ-1.2)**:
   - Return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })`.

**Post-condition**: `principal_cents == held_cents + released_cents + refunded_cents` holds trivially (`principal_cents == principal_cents + 0 + 0`), with all balances non-negative.

### 3.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

Evaluation proceeds in strict precedence order:

1. **Step 1 — Idempotency Check (REQ-2.1)**:
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If `true`, immediately return `Ok(ledger.clone())` without inspecting `ledger.state`, `event.action`, or `event.amount_cents`. This guarantees duplicate replays succeed unchanged in `Funded`, `Frozen`, and `Closed` states.

2. **Step 2 — Exhaustive `(ledger.state, event.action)` Transition Table (REQ-3, REQ-4, REQ-5)**:

   | `(ledger.state, event.action)` | Validation & Transition Behavior |
   | :--- | :--- |
   | `(Closed, _)` | Return `Err(EscrowError::EscrowClosed)` (REQ-3.1). |
   | `(Funded, Freeze)` | Require `event.amount_cents == 0`; else `Err(InvalidAmount { action, amount_cents, held_cents })` (REQ-4.1). Return new ledger with `state = Frozen`, identical balances, and `event.event_id` appended (REQ-4.2). |
   | `(Frozen, Unfreeze)` | Require `event.amount_cents == 0`; else `Err(InvalidAmount { action, amount_cents, held_cents })` (REQ-4.1). Return new ledger with `state = Funded`, identical balances, and `event.event_id` appended (REQ-4.4). |
   | `(Funded, Release)` | Delegate to payout helper for `Release` (REQ-5.2, REQ-5.3, REQ-5.5). |
   | `(Funded, Refund)` | Delegate to payout helper for `Refund` (REQ-5.2, REQ-5.4, REQ-5.5). |
   | `(Funded, Unfreeze)` | Return `Err(InvalidStateTransition { state: Funded, action: Unfreeze })` (REQ-4.5). |
   | `(Frozen, Freeze)` | Return `Err(InvalidStateTransition { state: Frozen, action: Freeze })` (REQ-4.3). |
   | `(Frozen, Release)` | Return `Err(InvalidStateTransition { state: Frozen, action: Release })` (REQ-5.1). |
   | `(Frozen, Refund)` | Return `Err(InvalidStateTransition { state: Frozen, action: Refund })` (REQ-5.1). |

3. **Step 3 — Payout Helper (`apply_payout`) for `(Funded, Release | Refund)`**:
   - **Bounds Check (REQ-5.2)**:
     - If `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
   - **Checked Arithmetic (REQ-6.1, REQ-6.2)**:
     - `let new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
     - For `ActionKind::Release`:
       - `let new_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
       - `let new_refunded = ledger.refunded_cents;`
     - For `ActionKind::Refund`:
       - `let new_released = ledger.released_cents;`
       - `let new_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
   - **Closure Rule (REQ-5.5)**:
     - `let next_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded };`
   - **Event History Append**:
     - Clone `ledger.applied_event_ids` and push `event.event_id.clone()`.
   - Return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: new_held, released_cents: new_released, refunded_cents: new_refunded, state: next_state, applied_event_ids })`.

### Helper Function Decomposition

To keep `apply_escrow_event` concise and readable without code duplication:
- `fn with_state_and_event(ledger: &EscrowLedger, next_state: EscrowState, event_id: &str) -> EscrowLedger`: builds a new ledger preserving all cent balances, updating `state`, and appending `event_id`.
- `fn apply_payout(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`: handles range validation, checked cent transfer for `Release`/`Refund`, automatic `Closed` transition when `new_held == 0`, and event ID recording.

---

## 4. Invariants, Edge Cases & Error Handling

### Conservation Invariant (REQ-6.1)
- On `open_escrow(p)` (`p > 0`): `held = p`, `released = 0`, `refunded = 0`, so `held + released + refunded == p`.
- On `Freeze` / `Unfreeze`: all cent fields are copied verbatim, preserving the sum.
- On `Release(a)` (`1 <= a <= held`): `held` decreases by `a` and `released` increases by `a` using checked arithmetic; sum is unchanged and `new_held >= 0`.
- On `Refund(a)` (`1 <= a <= held`): `held` decreases by `a` and `refunded` increases by `a` using checked arithmetic; sum is unchanged and `new_held >= 0`.

### Overflow Containment (REQ-6.2)
- Because `EscrowLedger` fields are `pub`, a caller could manually construct a ledger with `released_cents = i64::MAX` or `refunded_cents = i64::MAX` and `held_cents > 0`. Using `checked_add` and `checked_sub` guarantees `Err(EscrowError::ArithmeticOverflow)` is returned cleanly without wrapping or panicking.

### Precedence Edge Cases
- **Duplicate `event_id` with mismatched action/amount or in `Closed`/`Frozen` state**: Idempotency check runs first and returns `Ok(ledger.clone())` without mutating `applied_event_ids`.
- **Closed ledger with any unseen `event_id` (even with invalid amount)**: `Closed` state check runs before amount validation and returns `Err(EscrowError::EscrowClosed)`.
- **Invalid transition with non-zero amount (e.g., `Freeze` while `Frozen`, `Unfreeze` while `Funded`, `Release` while `Frozen`)**: State-action match rejects the illegal transition with `Err(EscrowError::InvalidStateTransition { state, action })`.
- **Valid `Freeze`/`Unfreeze` state with non-zero amount (`> 0` or `< 0`)**: Rejected with `Err(EscrowError::InvalidAmount { action, amount_cents, held_cents })`.

### Complexity
- `open_escrow`: $O(1)$ time and space.
- `apply_escrow_event`: $O(n)$ time and space where $n = \text{ledger.applied\_event\_ids.len()}$ (linear scan for duplicate `event_id` and cloning `applied_event_ids` for immutable return).

---

## 5. Verification Strategy (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will exercise the crate solely through its public API and verify:
1. **Opening (`REQ-1`)**: Positive principals (`1`, `10_000`, `i64::MAX`) initialize cleanly; `0`, `-1`, `-500`, `i64::MIN` return `Err(EscrowError::InvalidPrincipal { .. })`.
2. **Partial & Full Payouts (`REQ-5`, `REQ-6.1`)**: Partial `Release` keeps `Funded`, remaining `Refund` (or `Release`) depletes `held_cents` to `0` and transitions to `Closed`, exact cent conservation holds at every step, and original `EscrowLedger` remains untouched.
3. **Payout Bounds (`REQ-5.2`)**: `0`, negative (`-100`), and `held_cents + 1` amounts return `Err(EscrowError::InvalidAmount { .. })` for both `Release` and `Refund`.
4. **Freeze & Unfreeze (`REQ-4`, `REQ-5.1`)**: `Funded -> Frozen` blocks `Release`, `Refund`, and duplicate `Freeze`; `Frozen -> Funded` re-enables payouts; `Unfreeze` on `Funded` fails with `InvalidStateTransition`; non-zero amounts on `Freeze`/`Unfreeze` fail with `InvalidAmount`.
5. **Terminal Closure (`REQ-3`)**: `Closed` ledger rejects new `Release`, `Refund`, `Freeze`, and `Unfreeze` events with `Err(EscrowError::EscrowClosed)`.
6. **Idempotency (`REQ-2`)**: Replaying previously applied `event_id`s in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` with identical balances, state, and `applied_event_ids` length.
7. **Arithmetic Overflow (`REQ-6.2`)**: Crafted ledger with `released_cents = i64::MAX` / `refunded_cents = i64::MAX` and `held_cents = 10` returns `Err(EscrowError::ArithmeticOverflow)` on payout.
8. **Error Trait Compliance**: Verify `Display` produces non-empty descriptive messages and `EscrowError` satisfies `std::error::Error`.

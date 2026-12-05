# Design Document: `escrow_rs` — Deterministic Escrow Ledger Crate

## 1. Architecture & Crate Layout

`escrow_rs` is a pure, zero-dependency Rust 2024 edition library crate implementing an immutable, event-sourced escrow ledger with exact `i64` cent arithmetic and total error handling.

### 1.1 Module Structure

```
escrow_rs/
├── Cargo.toml           # Package metadata (name = "escrow_rs", edition = "2024")
├── src/
│   └── lib.rs           # Public domain types, EscrowError, open_escrow, apply_escrow_event
└── tests/
    └── escrow_test.rs   # Integration test suite covering all EARS requirements & edge cases
```

### 1.2 Architectural Principles
- **Immutability & Value Semantics**: `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and returns a new `Result<EscrowLedger, EscrowError>` without mutating inputs.
- **Zero Panics in Library Code**: No `unwrap()`, `expect()`, `panic!`, `unreachable!`, or unchecked arithmetic in `src/lib.rs`.
- **Exact Integer Arithmetic**: All monetary balances use `i64` cents with `checked_sub` and `checked_add`, strictly preserving `held_cents + released_cents + refunded_cents == principal_cents` with zero floating-point operations.
- **Zero External Dependencies**: Relies solely on the Rust standard library (`std::fmt`, `std::error::Error`).

---

## 2. Public API Definitions (`src/lib.rs`)

All public types, variants, fields, trait derivations, and function signatures match `spec.md` verbatim:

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
    InvalidStateForAction { state: EscrowState, action: ActionKind },
    NonZeroAmountForStateAction { action: ActionKind, amount_cents: i64 },
    InvalidPayoutAmount { amount_cents: i64, held_cents: i64 },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

### 2.1 `Display` and `Error` Implementations for `EscrowError`

`EscrowError` implements `fmt::Display` with clear, diagnostic messages for each variant and `std::error::Error` (default implementation):

- `InvalidPrincipal { principal_cents }` -> `"invalid escrow principal: {principal_cents} cents (must be > 0)"`
- `EscrowClosed` -> `"escrow is closed and cannot accept new events"`
- `InvalidStateForAction { state, action }` -> `"action {action:?} is not valid while escrow is in state {state:?}"`
- `NonZeroAmountForStateAction { action, amount_cents }` -> `"state transition action {action:?} requires amount_cents == 0, got {amount_cents}"`
- `InvalidPayoutAmount { amount_cents, held_cents }` -> `"invalid payout amount {amount_cents} cents for held balance {held_cents} cents"`
- `ArithmeticOverflow` -> `"arithmetic overflow while updating escrow balances"`

---

## 3. State Machine & Algorithms

### 3.1 State Transition Matrix (New Non-Duplicate Events)

| Current State | `Release` (`1..=held`) | `Refund` (`1..=held`) | `Freeze` (`amount == 0`) | `Unfreeze` (`amount == 0`) |
|---|---|---|---|---|
| `Funded` | `Funded` (if `new_held > 0`) or `Closed` (if `new_held == 0`) | `Funded` (if `new_held > 0`) or `Closed` (if `new_held == 0`) | `Frozen` | `Err(InvalidStateForAction)` |
| `Frozen` | `Err(InvalidStateForAction)` | `Err(InvalidStateForAction)` | `Err(InvalidStateForAction)` | `Funded` |
| `Closed` | `Err(EscrowClosed)` | `Err(EscrowClosed)` | `Err(EscrowClosed)` | `Err(EscrowClosed)` |

### 3.2 `open_escrow(principal_cents: i64)` Algorithm

1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })` (REQ-OPEN-01).
2. Construct and return `Ok(EscrowLedger)` (REQ-OPEN-02):
   - `principal_cents`
   - `held_cents: principal_cents`
   - `released_cents: 0`
   - `refunded_cents: 0`
   - `state: EscrowState::Funded`
   - `applied_event_ids: Vec::new()`

### 3.3 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent)` Algorithm

Validation and transition checks execute in strict deterministic precedence:

1. **Idempotency Check (REQ-IDEM-01)** — *highest precedence, applies in all states (`Funded`, `Frozen`, `Closed`)*:
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If found, immediately return `Ok(ledger.clone())` without altering any balances, state, or `applied_event_ids`.

2. **Closed State Guard (REQ-CLOSED-01)** — *applies to all `ActionKind` variants for unseen `event_id`*:
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::EscrowClosed)`.

3. **Action Dispatch**:
   - **State-Only Actions (`ActionKind::Freeze` | `ActionKind::Unfreeze`)**:
     1. Check `event.amount_cents != 0` first (REQ-FREEZE-01): if non-zero, return `Err(EscrowError::NonZeroAmountForStateAction { action: event.action, amount_cents: event.amount_cents })`.
     2. Match `(ledger.state, event.action)`:
        - `(EscrowState::Funded, ActionKind::Freeze)` -> `next_state = EscrowState::Frozen` (REQ-FREEZE-02).
        - `(EscrowState::Frozen, ActionKind::Unfreeze)` -> `next_state = EscrowState::Funded` (REQ-FREEZE-03).
        - Any other combination (`(Frozen, Freeze)` or `(Funded, Unfreeze)`) -> return `Err(EscrowError::InvalidStateForAction { state: ledger.state, action: event.action })` (REQ-FREEZE-04, REQ-FREEZE-05).
     3. Return cloned ledger with `state = next_state` and `event.event_id.clone()` appended to `applied_event_ids` (REQ-IDEM-02).

   - **Payout Actions (`ActionKind::Release` | `ActionKind::Refund`)**:
     1. Require `ledger.state == EscrowState::Funded` (REQ-PAY-01). If `ledger.state != EscrowState::Funded` (i.e., `Frozen`), return `Err(EscrowError::InvalidStateForAction { state: ledger.state, action: event.action })`.
     2. Validate payout bounds (REQ-PAY-02): if `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidPayoutAmount { amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
     3. Compute updated balances with checked integer arithmetic (REQ-PAY-03, REQ-PAY-04, REQ-INV-01):
        - `new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`
        - For `ActionKind::Release`:
          - `new_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`
          - `new_refunded = ledger.refunded_cents`
        - For `ActionKind::Refund`:
          - `new_released = ledger.released_cents`
          - `new_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`
     4. Determine next state:
        - `next_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
     5. Build `next_event_ids` by cloning `ledger.applied_event_ids` and pushing `event.event_id.clone()` (REQ-IDEM-02).
     6. Return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: new_held, released_cents: new_released, refunded_cents: new_refunded, state: next_state, applied_event_ids: next_event_ids })`.

### 3.4 Internal Helper Structure

To keep `apply_escrow_event` concise and cohesive:
- `append_event_id(existing: &[String], event_id: &str) -> Vec<String>`: allocates `Vec::with_capacity(existing.len() + 1)`, clones existing IDs, pushes `event_id.to_owned()`.
- `apply_state_action(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`: encapsulates `Freeze` / `Unfreeze` validation and transition.
- `apply_payout_action(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`: encapsulates `Release` / `Refund` validation, checked arithmetic, auto-close transition, and ledger construction.

---

## 4. Invariants & Error-Handling Guarantees

1. **Monetary Conservation (REQ-INV-01)**:
   - Base case (`open_escrow`): `held_cents (P) + released_cents (0) + refunded_cents (0) == principal_cents (P)`.
   - Inductive step (`Freeze` / `Unfreeze`): balances are unchanged.
   - Inductive step (`Release` by `A`): `(held - A) + (released + A) + refunded == held + released + refunded == principal`.
   - Inductive step (`Refund` by `A`): `(held - A) + released + (refunded + A) == held + released + refunded == principal`.
   - Overflow safety: `checked_sub` and `checked_add` return `Err(EscrowError::ArithmeticOverflow)` if a caller constructs a synthetic `EscrowLedger` whose `released_cents` or `refunded_cents` would overflow `i64::MAX`.
2. **Panic-Free Execution (REQ-INV-02)**:
   - All fallible paths use `Result` and `?`. No indexing, unwrapping, or unchecked arithmetic.
3. **Input Immutability (REQ-IDEM-02)**:
   - `apply_escrow_event` accepts `&EscrowLedger` (shared immutable reference), guaranteeing at compile time that the input ledger is never mutated.
4. **Complexity**:
   - Time complexity: `O(n)` per `apply_escrow_event` where `n = ledger.applied_event_ids.len()` (duplicate scan + vector clone).
   - Space complexity: `O(n)` for the returned `EscrowLedger`.

---

## 5. Verification & Test Strategy (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will verify:
1. **Opening**: positive principal (`1`, `10_000`, `i64::MAX`) succeeds; `0`, `-1`, `-500`, `i64::MIN` return `InvalidPrincipal`.
2. **Partial & Full Payouts**: sequential `Release` and `Refund` events conserve cents, keep `Funded` while `held_cents > 0`, and auto-transition to `Closed` when `held_cents == 0` (for both final `Release` and final `Refund`).
3. **Payout Bounds**: `amount_cents == 0`, negative amounts, and `amount_cents == held_cents + 1` return `InvalidPayoutAmount`.
4. **Freeze / Unfreeze Lifecycle**: `Funded -> Frozen -> Funded`, payouts rejected with `InvalidStateForAction` while `Frozen`, double-`Freeze` and `Funded`+`Unfreeze` rejected with `InvalidStateForAction`, and non-zero `amount_cents` (`100`, `-1`) rejected with `NonZeroAmountForStateAction`.
5. **Closed State Enforcement**: all four `ActionKind` variants with new `event_id`s return `EscrowClosed` once `Closed`.
6. **Idempotency Across All States**: replaying a previously applied `event_id` in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` unchanged.
7. **Overflow Protection**: synthetic `EscrowLedger` with `released_cents == i64::MAX` (or `refunded_cents == i64::MAX`) returns `Err(EscrowError::ArithmeticOverflow)` instead of panicking or wrapping.
8. **Error Trait Compliance**: `EscrowError` formats non-empty `Display` strings for all variants and satisfies `std::error::Error`.

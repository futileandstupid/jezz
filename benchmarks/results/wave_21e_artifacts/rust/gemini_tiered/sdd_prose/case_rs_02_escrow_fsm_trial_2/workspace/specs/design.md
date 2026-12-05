# Design Document: `escrow_rs` Escrow Ledger Crate

## 1. Architecture & Crate Layout

`escrow_rs` is a self-contained, zero-dependency Rust 2024 edition library crate implementing a pure, event-driven financial escrow ledger using exact `i64` integer cent arithmetic.

### Directory Structure

```
.
├── Cargo.toml            # Package manifest (name = "escrow_rs", edition = "2024")
├── src/
│   └── lib.rs            # Public types, EscrowError Display/Error impls, open_escrow, apply_escrow_event
└── tests/
    └── escrow_test.rs    # Integration test suite covering all EARS requirements and edge cases
```

### Design Principles

- **Zero External Dependencies**: Uses only the Rust standard library (`std::fmt`, `std::error::Error`) to keep the crate minimal, auditable, and deterministic.
- **Pure Functional Transitions**: `apply_escrow_event` accepts `&EscrowLedger` and `&EscrowEvent` and returns a newly constructed `EscrowLedger` on success without mutating inputs.
- **Exact Integer Arithmetic**: All balances and amounts are represented as `i64` cents and updated exclusively via `checked_sub` and `checked_add`. No floating-point types (`f32`/`f64`) are used anywhere.
- **Panic-Free Library Code**: `src/lib.rs` contains zero calls to `unwrap()`, `expect()`, `panic!()`, `unreachable!()`, or unchecked indexing/arithmetic.
- **Exhaustive State-Action Dispatch**: State transitions are governed by an exhaustive `match (ledger.state, event.action)` transition table so the Rust compiler enforces coverage of all `(EscrowState, ActionKind)` pairs.

---

## 2. Public API & Data Model

All public items are defined directly in `src/lib.rs` with the exact signatures specified in `spec.md`.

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
    EscrowFrozen { action: ActionKind },
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

### Trait Implementations

- `impl fmt::Display for EscrowError`: Formats each variant into a clear, human-readable diagnostic message including its structured fields (`principal_cents`, `action`, `amount_cents`, `held_cents`, `state`).
- `impl Error for EscrowError {}`: Standard error trait implementation enabling ergonomic error propagation (`?`) with `Box<dyn Error>` and downstream error frameworks.

---

## 3. State Machine & Transition Matrix

After the idempotency pre-check passes (i.e., `event.event_id` is not in `ledger.applied_event_ids`), every `(EscrowState, ActionKind)` pair resolves deterministically according to the following transition table:

| Current State | `ActionKind` | Guard Condition | Resulting State / Error |
| :--- | :--- | :--- | :--- |
| `Closed` | Any (`Release`, `Refund`, `Freeze`, `Unfreeze`) | None | `Err(EscrowError::EscrowClosed)` |
| `Funded` | `Freeze` | `amount_cents == 0` | `Ok(Frozen)` (balances unchanged) |
| `Funded` | `Freeze` | `amount_cents != 0` | `Err(EscrowError::InvalidAmount { action: Freeze, amount_cents, held_cents })` |
| `Funded` | `Unfreeze` | None | `Err(EscrowError::InvalidStateTransition { state: Funded, action: Unfreeze })` |
| `Funded` | `Release` | `1 <= amount_cents <= held_cents` | `Ok(Closed)` if `new_held == 0` else `Ok(Funded)` |
| `Funded` | `Release` | `amount_cents < 1 \|\| amount_cents > held_cents` | `Err(EscrowError::InvalidAmount { action: Release, amount_cents, held_cents })` |
| `Funded` | `Refund` | `1 <= amount_cents <= held_cents` | `Ok(Closed)` if `new_held == 0` else `Ok(Funded)` |
| `Funded` | `Refund` | `amount_cents < 1 \|\| amount_cents > held_cents` | `Err(EscrowError::InvalidAmount { action: Refund, amount_cents, held_cents })` |
| `Frozen` | `Unfreeze` | `amount_cents == 0` | `Ok(Funded)` (balances unchanged) |
| `Frozen` | `Unfreeze` | `amount_cents != 0` | `Err(EscrowError::InvalidAmount { action: Unfreeze, amount_cents, held_cents })` |
| `Frozen` | `Freeze` | None | `Err(EscrowError::InvalidStateTransition { state: Frozen, action: Freeze })` |
| `Frozen` | `Release` | None | `Err(EscrowError::EscrowFrozen { action: Release })` |
| `Frozen` | `Refund` | None | `Err(EscrowError::EscrowFrozen { action: Refund })` |

---

## 4. Algorithms & Control Flow

### 4.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`

1. **Validate Principal (REQ-1.2)**:
   - If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
2. **Initialize Ledger (REQ-1.1)**:
   - Return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })`.

**Complexity**: $O(1)$ time and space.

### 4.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

1. **Idempotency Check — Highest Precedence (REQ-2.1)**:
   - Check `if ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If found, immediately return `Ok(ledger.clone())` without inspecting `ledger.state`, `event.action`, or `event.amount_cents`. This guarantees duplicate replay safety across `Funded`, `Frozen`, and `Closed` states.
2. **State-Action Dispatch (REQ-3, REQ-4, REQ-5)**:
   - Match exhaustively on `(ledger.state, event.action)`:
     - `(EscrowState::Closed, _)` => return `Err(EscrowError::EscrowClosed)` (REQ-3.1).
     - `(EscrowState::Frozen, ActionKind::Release | ActionKind::Refund)` => return `Err(EscrowError::EscrowFrozen { action: event.action })` (REQ-5.1).
     - `(EscrowState::Frozen, ActionKind::Freeze)` => return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Frozen, action: ActionKind::Freeze })` (REQ-4.3).
     - `(EscrowState::Funded, ActionKind::Unfreeze)` => return `Err(EscrowError::InvalidStateTransition { state: EscrowState::Funded, action: ActionKind::Unfreeze })` (REQ-4.5).
     - `(EscrowState::Funded, ActionKind::Freeze)` =>
       - If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount { action: ActionKind::Freeze, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-4.1).
       - Clone `ledger`, set `state = EscrowState::Frozen`, append `event.event_id.clone()` to `applied_event_ids`, and return `Ok(next)` (REQ-4.2).
     - `(EscrowState::Frozen, ActionKind::Unfreeze)` =>
       - If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount { action: ActionKind::Unfreeze, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-4.1).
       - Clone `ledger`, set `state = EscrowState::Funded`, append `event.event_id.clone()` to `applied_event_ids`, and return `Ok(next)` (REQ-4.4).
     - `(EscrowState::Funded, ActionKind::Release | ActionKind::Refund)` => delegate to private helper `apply_payout(ledger, event)` (REQ-5.2, REQ-5.3, REQ-5.4, REQ-6.1).

### 4.3 Private Helper `apply_payout(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

1. **Range Validation (REQ-5.2)**:
   - If `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
2. **Checked Arithmetic Updates (REQ-6.1)**:
   - `let new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
   - Match `event.action`:
     - `ActionKind::Release` =>
       - `let new_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
       - `new_refunded = ledger.refunded_cents`
     - `ActionKind::Refund` =>
       - `let new_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
       - `new_released = ledger.released_cents`
3. **Auto-Close Determination (REQ-5.3, REQ-5.4)**:
   - `let next_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded };`
4. **Ledger Construction (REQ-6.3)**:
   - Clone `ledger.applied_event_ids` and push `event.event_id.clone()`.
   - Return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: new_held, released_cents: new_released, refunded_cents: new_refunded, state: next_state, applied_event_ids })`.

**Complexity**: $O(n)$ time and space where $n = \text{applied\_event\_ids.len()}$ (due to duplicate scan and vector clone for immutable return value).

---

## 5. Invariants & Error-Handling Behavior

### Monetary Conservation Invariant (REQ-6.2)

For every ledger produced by `open_escrow` and `apply_escrow_event`:

$$\text{principal\_cents} = \text{held\_cents} + \text{released\_cents} + \text{refunded\_cents}$$

- **Base Case (`open_escrow`)**: `held_cents = principal_cents`, `released_cents = 0`, `refunded_cents = 0` $\implies$ sum equals `principal_cents`.
- **Inductive Step (`Freeze` / `Unfreeze` / Duplicate)**: All four cent fields are unchanged.
- **Inductive Step (`Release` / `Refund`)**: `held_cents` decreases by `amount_cents` via `checked_sub`, and exactly one of `released_cents` or `refunded_cents` increases by `amount_cents` via `checked_add`. If either operation overflows `i64`, `Err(EscrowError::ArithmeticOverflow)` is returned before producing a ledger. Hence the sum is strictly conserved.

### Error Semantics

| Variant | Trigger Condition |
| :--- | :--- |
| `InvalidPrincipal { principal_cents }` | `open_escrow` called with `principal_cents <= 0` |
| `InvalidAmount { action, amount_cents, held_cents }` | `Freeze`/`Unfreeze` with `amount_cents != 0` in a valid state, or `Release`/`Refund` in `Funded` state with `amount_cents < 1` or `amount_cents > held_cents` |
| `EscrowClosed` | Non-duplicate event applied when `ledger.state == EscrowState::Closed` |
| `EscrowFrozen { action }` | Non-duplicate `Release` or `Refund` applied when `ledger.state == EscrowState::Frozen` |
| `InvalidStateTransition { state, action }` | Non-duplicate `Freeze` when `Frozen`, or `Unfreeze` when `Funded` |
| `ArithmeticOverflow` | Checked `i64` addition or subtraction overflows (e.g., on a manually constructed ledger with `released_cents == i64::MAX`) |

---

## 6. Verification & Integration Test Strategy

`tests/escrow_test.rs` will verify the public API from the perspective of an external crate consumer using `#[test]` functions:

1. **Initialization (`REQ-1`)**: Positive principal succeeds with exact fields and empty `applied_event_ids`; `0`, `-1`, and `i64::MIN` return `Err(EscrowError::InvalidPrincipal { .. })`.
2. **Partial & Full Payouts (`REQ-5`, `REQ-6.2`)**: Partial `Release` and partial `Refund` stay `Funded` and conserve total cents; draining `held_cents` to `0` via either `Release` or `Refund` transitions state to `Closed`.
3. **Payout Range Validation (`REQ-5.2`)**: `0`, negative (`-10`), and over-held (`held_cents + 1`) amounts return `Err(EscrowError::InvalidAmount { .. })` for both `Release` and `Refund`.
4. **Freeze / Unfreeze Lifecycle (`REQ-4`, `REQ-5.1`)**: `Freeze` transitions `Funded -> Frozen`, blocks `Release` and `Refund` with `Err(EscrowError::EscrowFrozen { .. })`, rejects duplicate `Freeze` with `InvalidStateTransition`, `Unfreeze` transitions `Frozen -> Funded`, rejects `Unfreeze` on `Funded` with `InvalidStateTransition`, and rejects non-zero amounts on `Freeze`/`Unfreeze` with `InvalidAmount`.
5. **Idempotent Replay (`REQ-2`)**: Re-applying an existing `event_id` in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` without altering balances, state, or `applied_event_ids`.
6. **Terminal Closure (`REQ-3`)**: A `Closed` ledger rejects new `event_id`s for all four `ActionKind` variants with `Err(EscrowError::EscrowClosed)`.
7. **Overflow & Immutability (`REQ-6.1`, `REQ-6.3`)**: Manually constructed ledger with `released_cents: i64::MAX` / `refunded_cents: i64::MAX` returns `Err(EscrowError::ArithmeticOverflow)` on `Release`/`Refund`; input ledger remains unmodified across calls; `EscrowError` implements `Display` and `std::error::Error`.

# design.md
# Architecture & Design: `escrow_rs`

## 1. Module & Crate Architecture

`escrow_rs` is a pure-Rust, zero-dependency library crate targeting **Rust 2024 edition**.

### Directory Layout

```
escrow_rs/
├── Cargo.toml           # Package manifest (`name = "escrow_rs"`, `edition = "2024"`)
├── src/
│   └── lib.rs           # Public domain types, error types, and pure state-transition functions
└── tests/
    └── escrow_test.rs   # Integration test suite covering all EARS requirements & edge cases
```

### Design Principles
- **Pure, Immutable State Transitions:** `open_escrow` and `apply_escrow_event` are pure functions. `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and returns a new `Result<EscrowLedger, EscrowError>`, leaving the caller's input ledger untouched on both `Ok` and `Err` paths.
- **Exact Integer Arithmetic:** All monetary values use `i64` cents. No floating-point types or operations exist anywhere in the crate.
- **Panic-Free Library Code:** `src/lib.rs` contains zero `unwrap()`, `expect()`, or `panic!()` calls. All invalid inputs and illegal state transitions return explicit `Err(EscrowError)` values.
- **Strict Conservation Invariant:** Every valid ledger satisfies:
  `principal_cents == held_cents + released_cents + refunded_cents`
  with `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, and `principal_cents > 0`.

---

## 2. Public API & Data Model (`src/lib.rs`)

All public types and functions match `spec.md` verbatim:

```rust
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
    ClosedLedger,
    InvalidStateForAction { state: EscrowState, action: ActionKind },
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

---

## 3. Algorithms & State Machine

### 3.1 State Transition Diagram

```text
                   Freeze (amount == 0)
  +------------+  --------------------->  +------------+
  |   Funded   |                          |   Frozen   |
  +------------+  <---------------------  +------------+
        |          Unfreeze (amount == 0)
        |
        | Release / Refund (1 <= amount <= held_cents)
        | when resulting held_cents == 0
        v
  +------------+
  |   Closed   |  (Terminal: rejects all non-duplicate events)
  +------------+
```

### 3.2 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`

1. **Validate Principal (REQ-01):**
   If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
2. **Initialize Ledger (REQ-02):**
   Return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })`.

### 3.3 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

Evaluation order is strictly layered so that idempotency and terminal-state guarantees take precedence cleanly:

1. **Idempotency Check (REQ-03):**
   Check if `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If true, immediately return `Ok(ledger.clone())` regardless of `ledger.state` (`Funded`, `Frozen`, or `Closed`).

2. **Terminal Closed Check (REQ-04):**
   If `ledger.state == EscrowState::Closed`, immediately return `Err(EscrowError::ClosedLedger)`.

3. **Action Dispatch (on `Funded` or `Frozen` ledgers):**

   - **`ActionKind::Freeze`:**
     1. *Zero-Amount Rule (REQ-05):* If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
     2. *State Check (REQ-06):* If `ledger.state != EscrowState::Funded`, return `Err(EscrowError::InvalidStateForAction { state: ledger.state, action: event.action })`.
     3. *Transition:* Clone `ledger`, set `state = EscrowState::Frozen`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(next)`.

   - **`ActionKind::Unfreeze`:**
     1. *Zero-Amount Rule (REQ-05):* If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
     2. *State Check (REQ-07):* If `ledger.state != EscrowState::Frozen`, return `Err(EscrowError::InvalidStateForAction { state: ledger.state, action: event.action })`.
     3. *Transition:* Clone `ledger`, set `state = EscrowState::Funded`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(next)`.

   - **`ActionKind::Release` | `ActionKind::Refund`:**
     Handled via a single shared payout helper (`apply_payout(ledger, event)`) to avoid duplicating validation, arithmetic, and auto-close logic:
     1. *State Check (REQ-08):* If `ledger.state != EscrowState::Funded` (i.e., `Frozen`), return `Err(EscrowError::InvalidStateForAction { state: ledger.state, action: event.action })`.
     2. *Bounds Check (REQ-09):* If `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
     3. *Exact Integer Accounting & Auto-Close (REQ-10, REQ-11, REQ-12):*
        - Compute `new_held = ledger.held_cents - event.amount_cents`.
        - For `Release`: `new_released = ledger.released_cents + event.amount_cents`, `new_refunded = ledger.refunded_cents`.
        - For `Refund`: `new_released = ledger.released_cents`, `new_refunded = ledger.refunded_cents + event.amount_cents`.
        - Compute `new_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
        - Clone `applied_event_ids` and push `event.event_id.clone()`.
        - Return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: new_held, released_cents: new_released, refunded_cents: new_refunded, state: new_state, applied_event_ids })`.

### 3.4 Conservation & Overflow Analysis
Because `principal_cents > 0`, `released_cents >= 0`, `refunded_cents >= 0`, and `held_cents + released_cents + refunded_cents == principal_cents <= i64::MAX`:
- `1 <= event.amount_cents <= ledger.held_cents` guarantees `new_held >= 0` (no underflow).
- `ledger.released_cents + event.amount_cents <= ledger.released_cents + ledger.held_cents <= ledger.principal_cents <= i64::MAX` (and symmetrically for `refunded_cents`), guaranteeing no `i64` overflow.

---

## 4. Error Handling & `Display` / `Error` Traits

`EscrowError` implements `std::fmt::Display` and `std::error::Error` with clear, diagnostic messages:

- `EscrowError::InvalidPrincipal { principal_cents }` -> `"invalid principal {principal_cents}: must be greater than 0"`
- `EscrowError::ClosedLedger` -> `"cannot apply event to a closed escrow ledger"`
- `EscrowError::InvalidStateForAction { state, action }` -> `"action {action:?} is not valid in state {state:?}"`
- `EscrowError::InvalidAmount { action, amount_cents, held_cents }` -> `"invalid amount {amount_cents} for {action:?} with {held_cents} cents held"`

`impl std::error::Error for EscrowError {}` uses default trait methods (no inner source error).

---

## 5. Verification Strategy (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will verify every EARS requirement and acceptance scenario:
1. **Open Escrow (REQ-01, REQ-02):** positive principal initializes `Funded` ledger; `0` and negative principals return `Err(EscrowError::InvalidPrincipal { .. })`.
2. **Idempotency (REQ-03):** duplicate `event_id` returns `Ok(ledger.clone())` unchanged in `Funded`, `Frozen`, and `Closed` states.
3. **Closed Rejection (REQ-04):** new `event_id` on `Closed` ledger returns `Err(EscrowError::ClosedLedger)` for all `ActionKind` variants.
4. **Freeze / Unfreeze Rules (REQ-05, REQ-06, REQ-07):**
   - Non-zero `amount_cents` returns `Err(EscrowError::InvalidAmount { .. })` on both `Funded` and `Frozen` ledgers.
   - `Freeze` transitions `Funded -> Frozen` and rejects `Frozen -> Frozen` with `InvalidStateForAction`.
   - `Unfreeze` transitions `Frozen -> Funded` and rejects `Funded -> Funded` with `InvalidStateForAction`.
5. **Payouts & Conservation (REQ-08, REQ-09, REQ-10, REQ-11, REQ-12):**
   - `Release` and `Refund` on `Frozen` return `Err(EscrowError::InvalidStateForAction { .. })`.
   - Out-of-bounds amounts (`0`, negative, `held_cents + 1`) return `Err(EscrowError::InvalidAmount { .. })`.
   - Partial `Release` / `Refund` keeps `Funded`; final payout reducing `held_cents` to `0` transitions to `Closed`.
   - Conservation invariant (`principal_cents == held_cents + released_cents + refunded_cents`) holds after every step.
6. **Error Trait Check:** `EscrowError` implements `std::fmt::Display` and `std::error::Error`.

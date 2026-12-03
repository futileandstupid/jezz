# design.md
# Design Document: `escrow_rs` Crate

## 1. Architecture & Module Layout

`escrow_rs` is a zero-dependency Rust (2024 edition) library crate implementing an immutable, idempotent, integer-cent escrow ledger state machine.

### File Structure
- `Cargo.toml` — Package manifest (`name = "escrow_rs"`, `edition = "2024"`, no external runtime dependencies).
- `src/lib.rs` — All public domain types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowError`), `std::fmt::Display` and `std::error::Error` implementations for `EscrowError`, and pure state-transition functions (`open_escrow`, `apply_escrow_event`).
- `tests/escrow_test.rs` — Integration test suite exercising normal lifecycle flows, idempotency across all states, state guards, boundary amounts, and cent conservation.

### Design Principles
1. **Immutability:** `apply_escrow_event` takes `&EscrowLedger` and `&EscrowEvent` and returns a new `EscrowLedger` value on success, leaving the input ledger untouched.
2. **Exact Integer Arithmetic:** All balances use `i64` integer cents with checked arithmetic (`checked_sub`, `checked_add`). Floating-point types are never used.
3. **Panic-Free Library Code:** `src/lib.rs` contains zero calls to `unwrap()`, `expect()`, or `panic!`. All validation and arithmetic edge cases map to `Result<EscrowLedger, EscrowError>`.

---

## 2. Exact Public API Definitions

All public items are exported at the crate root in `src/lib.rs`:

```rust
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
    EscrowFrozen,
    InvalidAmount { action: ActionKind, amount_cents: i64, held_cents: i64 },
    InvalidStateTransition { state: EscrowState, action: ActionKind },
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

---

## 3. Algorithms & State Machine

### 3.1 State Transition Table

| Current State | Event `action` | Amount Constraint | Next State | Balance Effect |
|---|---|---|---|---|
| Any (`Funded`, `Frozen`, `Closed`) | Any (duplicate `event_id`) | Ignored | Unchanged | Unchanged (`Ok(ledger.clone())`) |
| `Closed` | Any (new `event_id`) | N/A | Error | `Err(EscrowError::EscrowClosed)` |
| `Funded` | `Freeze` | `amount_cents == 0` | `Frozen` | Unchanged |
| `Funded` | `Freeze` | `amount_cents != 0` | Error | `Err(EscrowError::InvalidAmount { .. })` |
| `Funded` | `Unfreeze` | `amount_cents == 0` | Error | `Err(EscrowError::InvalidStateTransition { state: Funded, action: Unfreeze })` |
| `Funded` | `Unfreeze` | `amount_cents != 0` | Error | `Err(EscrowError::InvalidAmount { .. })` |
| `Funded` | `Release` | `1 <= amount_cents < held_cents` | `Funded` | `held_cents -= amount`, `released_cents += amount` |
| `Funded` | `Release` | `amount_cents == held_cents` | `Closed` | `held_cents = 0`, `released_cents += amount` |
| `Funded` | `Release` | `amount_cents < 1` or `amount_cents > held_cents` | Error | `Err(EscrowError::InvalidAmount { .. })` |
| `Funded` | `Refund` | `1 <= amount_cents < held_cents` | `Funded` | `held_cents -= amount`, `refunded_cents += amount` |
| `Funded` | `Refund` | `amount_cents == held_cents` | `Closed` | `held_cents = 0`, `refunded_cents += amount` |
| `Funded` | `Refund` | `amount_cents < 1` or `amount_cents > held_cents` | Error | `Err(EscrowError::InvalidAmount { .. })` |
| `Frozen` | `Unfreeze` | `amount_cents == 0` | `Funded` | Unchanged |
| `Frozen` | `Unfreeze` | `amount_cents != 0` | Error | `Err(EscrowError::InvalidAmount { .. })` |
| `Frozen` | `Freeze` | `amount_cents == 0` | Error | `Err(EscrowError::InvalidStateTransition { state: Frozen, action: Freeze })` |
| `Frozen` | `Freeze` | `amount_cents != 0` | Error | `Err(EscrowError::InvalidAmount { .. })` |
| `Frozen` | `Release` / `Refund` | Any | Error | `Err(EscrowError::EscrowFrozen)` |

### 3.2 `open_escrow(principal_cents: i64)`
1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
2. Construct and return:
   ```rust
   Ok(EscrowLedger {
       principal_cents,
       held_cents: principal_cents,
       released_cents: 0,
       refunded_cents: 0,
       state: EscrowState::Funded,
       applied_event_ids: Vec::new(),
   })
   ```

### 3.3 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent)`
Evaluation proceeds strictly in this order:
1. **Idempotency Check (REQ-2.1):**
   If `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)` is `true`, return `Ok(ledger.clone())` immediately, regardless of `ledger.state` or other event fields.
2. **Closed State Guard (REQ-3.1):**
   If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::EscrowClosed)`.
3. **Action Dispatch:**
   - **Control Actions (`ActionKind::Freeze` | `ActionKind::Unfreeze`):**
     - If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-4.1).
     - Match `(ledger.state, event.action)`:
       - `(EscrowState::Funded, ActionKind::Freeze)` => `next_state = EscrowState::Frozen` (REQ-4.2).
       - `(EscrowState::Frozen, ActionKind::Unfreeze)` => `next_state = EscrowState::Funded` (REQ-4.3).
       - `(EscrowState::Frozen, ActionKind::Freeze)` | `(EscrowState::Funded, ActionKind::Unfreeze)` => return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })` (REQ-4.4).
     - Clone `ledger.applied_event_ids`, push `event.event_id.clone()`, and return `Ok(EscrowLedger { state: next_state, applied_event_ids, ..ledger.clone() })`.
   - **Payout Actions (`ActionKind::Release` | `ActionKind::Refund`):**
     - If `ledger.state == EscrowState::Frozen`, return `Err(EscrowError::EscrowFrozen)` (REQ-5.1).
     - Validate `event.amount_cents >= 1 && event.amount_cents <= ledger.held_cents`. Otherwise return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-5.2).
     - Compute `next_held = ledger.held_cents.checked_sub(event.amount_cents)` (mapping `None` to `EscrowError::InvalidAmount`).
     - Depending on `event.action`:
       - `ActionKind::Release`: compute `next_released = ledger.released_cents.checked_add(event.amount_cents)` (mapping `None` to `EscrowError::InvalidAmount`), keeping `refunded_cents` unchanged.
       - `ActionKind::Refund`: compute `next_refunded = ledger.refunded_cents.checked_add(event.amount_cents)` (mapping `None` to `EscrowError::InvalidAmount`), keeping `released_cents` unchanged.
     - Set `next_state = if next_held == 0 { EscrowState::Closed } else { EscrowState::Funded }` (REQ-5.3, REQ-5.4).
     - Clone `ledger.applied_event_ids`, push `event.event_id.clone()`, and return `Ok(EscrowLedger { ... })`.

---

## 4. Error Handling & Trait Implementations

`EscrowError` implements `std::fmt::Display` and `std::error::Error`:
- `InvalidPrincipal { principal_cents }` — describes that `principal_cents` must be strictly positive.
- `EscrowClosed` — describes that the escrow is already closed and cannot accept new events.
- `EscrowFrozen` — describes that payouts are blocked while the escrow is frozen.
- `InvalidAmount { action, amount_cents, held_cents }` — describes the invalid amount for the given action and current held balance.
- `InvalidStateTransition { state, action }` — describes that `action` is not valid in `state`.

No `unwrap()`, `expect()`, or `panic!` is used anywhere in `src/lib.rs`.

---

## 5. Financial Conservation Invariant

For every `EscrowLedger` produced by `open_escrow` and `apply_escrow_event`:
- `open_escrow` initializes `held_cents = principal_cents`, `released_cents = 0`, `refunded_cents = 0`, satisfying `principal_cents == held_cents + released_cents + refunded_cents`.
- `Freeze` and `Unfreeze` preserve all four balance fields.
- `Release` subtracts `amount_cents` from `held_cents` and adds `amount_cents` to `released_cents` using checked `i64` arithmetic.
- `Refund` subtracts `amount_cents` from `held_cents` and adds `amount_cents` to `refunded_cents` using checked `i64` arithmetic.

Thus, `principal_cents == held_cents + released_cents + refunded_cents` holds by induction across all valid transitions.

---

## 6. Verification Strategy (`tests/escrow_test.rs`)

The integration test suite in `tests/escrow_test.rs` will cover:
1. **Opening (`open_escrow`):** positive principal succeeds with expected initial fields; `0` and negative principals return `Err(EscrowError::InvalidPrincipal { .. })`.
2. **Partial & Full Payouts:** sequential `Release` and `Refund` events conserve `principal_cents`, keep `Funded` while `held_cents > 0`, and transition to `Closed` when `held_cents == 0`.
3. **Idempotency:** replaying an existing `event_id` in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` without altering balances, state, or `applied_event_ids`.
4. **Closed Guard:** applying any new `event_id` (`Release`, `Refund`, `Freeze`, `Unfreeze`) in `Closed` state returns `Err(EscrowError::EscrowClosed)`.
5. **Freeze/Unfreeze Guards:** non-zero amount on `Freeze`/`Unfreeze` returns `Err(EscrowError::InvalidAmount { .. })`; `Freeze` on `Frozen` and `Unfreeze` on `Funded` return `Err(EscrowError::InvalidStateTransition { .. })`; `Release`/`Refund` on `Frozen` return `Err(EscrowError::EscrowFrozen)`.
6. **Payout Bounds:** `amount_cents <= 0` (including negative) and `amount_cents > held_cents` return `Err(EscrowError::InvalidAmount { .. })`.
7. **Error Trait Compliance:** verify `EscrowError` implements `std::fmt::Display` and `std::error::Error`.
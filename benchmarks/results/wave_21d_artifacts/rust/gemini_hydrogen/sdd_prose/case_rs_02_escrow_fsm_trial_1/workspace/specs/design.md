# design.md
# Design: `escrow_rs`

## 1. Architecture & Crate Layout

`escrow_rs` is a pure, deterministic Rust (2024 edition) library crate with zero runtime dependencies.

- `Cargo.toml` — Crate manifest (`edition = "2024"`, `name = "escrow_rs"`).
- `src/lib.rs` — Public types, error enum, state machine transition logic, and internal helpers.
- `tests/escrow_test.rs` — Integration test suite covering initialization, idempotency, state transitions, payouts, arithmetic safety, and conservation invariants.

### Design Principles
- **Immutability / Pure Transitions**: `open_escrow` and `apply_escrow_event` are pure functions that take `&EscrowLedger` and `&EscrowEvent` and return `Result<EscrowLedger, EscrowError>` without mutating inputs.
- **Integer-Only Exact Arithmetic**: All monetary values use `i64` cents with checked arithmetic (`checked_sub`, `checked_add`); floating-point types are strictly prohibited.
- **Panic-Free Library Code**: No `unwrap()`, `expect()`, or `panic!()` anywhere in `src/lib.rs`.

---

## 2. Public API Definitions (`src/lib.rs`)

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
    InvalidPrincipal,
    EscrowClosed,
    InvalidAmount,
    InsufficientFunds,
    InvalidStateTransition,
    Overflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

---

## 3. State Machine & Transitions

| Current State | Action | Preconditions | Next State | Balance Effect |
|---|---|---|---|---|
| Any (`Funded`, `Frozen`, `Closed`) | Any | `event.event_id` in `applied_event_ids` | Unchanged | Unchanged (idempotent `Ok(ledger.clone())`) |
| `Closed` | Any | Non-duplicate `event_id` | Error: `EscrowClosed` | None |
| `Funded` | `Freeze` | `amount_cents == 0` | `Frozen` | Unchanged |
| `Frozen` | `Freeze` | `amount_cents == 0` | Error: `InvalidStateTransition` | None |
| `Frozen` | `Unfreeze` | `amount_cents == 0` | `Funded` | Unchanged |
| `Funded` | `Unfreeze` | `amount_cents == 0` | Error: `InvalidStateTransition` | None |
| `Funded` | `Release` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `held -= amount`, `released += amount` |
| `Funded` | `Refund` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `held -= amount`, `refunded += amount` |
| `Frozen` | `Release` / `Refund` | Non-duplicate `event_id` | Error: `InvalidStateTransition` | None |

---

## 4. Algorithms & Control Flow

### 4.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`
1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal)`.
2. Construct and return `Ok(EscrowLedger)`:
   - `principal_cents`
   - `held_cents: principal_cents`
   - `released_cents: 0`
   - `refunded_cents: 0`
   - `state: EscrowState::Funded`
   - `applied_event_ids: Vec::new()`

### 4.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`
Validation proceeds in strict precedence order:
1. **Idempotency Check (REQ-03)**:
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If true, immediately return `Ok(ledger.clone())` regardless of `ledger.state` (`Funded`, `Frozen`, or `Closed`).
2. **Closed State Guard (REQ-04)**:
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::EscrowClosed)`.
3. **Action Dispatch**:
   - **`ActionKind::Freeze` / `ActionKind::Unfreeze`** (handled via a shared control-transition helper `apply_control_transition`):
     - Validate `event.amount_cents == 0`; otherwise return `Err(EscrowError::InvalidAmount)` (REQ-05).
     - Determine expected source state and target state:
       - `Freeze`: requires `EscrowState::Funded` -> transitions to `EscrowState::Frozen` (REQ-06, REQ-07).
       - `Unfreeze`: requires `EscrowState::Frozen` -> transitions to `EscrowState::Funded` (REQ-08, REQ-09).
     - If `ledger.state != expected_state`, return `Err(EscrowError::InvalidStateTransition)`.
     - Clone `ledger`, set `state = target_state`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(next)`.
   - **`ActionKind::Release` / `ActionKind::Refund`** (handled via a shared payout helper `apply_payout`):
     - Validate `ledger.state == EscrowState::Funded`; otherwise return `Err(EscrowError::InvalidStateTransition)` (REQ-10, since `Closed` is already handled in step 2).
     - Validate `event.amount_cents > 0`; otherwise return `Err(EscrowError::InvalidAmount)` (REQ-11).
     - Validate `event.amount_cents <= ledger.held_cents`; otherwise return `Err(EscrowError::InsufficientFunds)` (REQ-12).
     - Compute `new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::Overflow)?`.
     - For `Release`: compute `new_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::Overflow)?`, keeping `refunded_cents` unchanged.
     - For `Refund`: compute `new_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::Overflow)?`, keeping `released_cents` unchanged.
     - Compute `new_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded }` (REQ-13, REQ-14).
     - Clone `applied_event_ids` and push `event.event_id.clone()`.
     - Return `Ok(EscrowLedger { ... })`.

---

## 5. Error Handling & Precedence

- **Idempotency precedes all error checks**: A retried `event_id` that was previously applied always succeeds with `Ok(ledger.clone())`, even if the ledger is now `Frozen` or `Closed`, or even if the retried payload would otherwise fail state checks.
- **`EscrowClosed` precedes action-specific checks**: Any non-duplicate event against a `Closed` ledger returns `Err(EscrowError::EscrowClosed)`.
- **Control events (`Freeze`/`Unfreeze`)**: Amount check (`InvalidAmount` for `!= 0`) is evaluated before state transition check (`InvalidStateTransition`).
- **Payout events (`Release`/`Refund`)**: State check (`InvalidStateTransition` when `Frozen`) is evaluated before amount check (`InvalidAmount` for `<= 0`) and balance check (`InsufficientFunds` for `> held_cents`).
- **Arithmetic Overflow**: `checked_sub` and `checked_add` map `None` to `Err(EscrowError::Overflow)` without panicking.

---

## 6. Invariants & Conservation

- **Principal Conservation (REQ-16)**:
  - At `open_escrow`: `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0` -> sum equals `principal_cents`.
  - On `Freeze` / `Unfreeze`: balances are unchanged.
  - On `Release`: `held_cents` decreases by `amount_cents` and `released_cents` increases by `amount_cents`.
  - On `Refund`: `held_cents` decreases by `amount_cents` and `refunded_cents` increases by `amount_cents`.
  - Therefore `held_cents + released_cents + refunded_cents == principal_cents` holds inductively after every `Ok(...)` return.
- **No Panics or Floats (REQ-15)**: `src/lib.rs` contains zero `unwrap()`, `expect()`, `panic!()`, and zero `f32`/`f64` usage.

---

## 7. Verification Strategy (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will verify:
1. `open_escrow` with positive principal (`10_000`) and rejection of `0` and negative principals (`-500`, `i64::MIN`).
2. Partial `Release` followed by full `Refund` transitioning to `Closed` and conserving `principal_cents`.
3. Full `Release` transitioning directly to `Closed`.
4. Idempotency of duplicate `event_id` in `Funded`, `Frozen`, and `Closed` states.
5. Rejection of new `event_id` in `Closed` state with `EscrowError::EscrowClosed`.
6. `Freeze` / `Unfreeze` lifecycle: blocking payouts while `Frozen`, rejecting double `Freeze` or `Unfreeze` while `Funded`, rejecting non-zero amounts with `InvalidAmount`, and resuming payouts after `Unfreeze`.
7. Payout validation: `InvalidAmount` for `0` and negative amounts; `InsufficientFunds` when `amount_cents > held_cents`.
8. Overflow protection returning `EscrowError::Overflow` when `checked_add` would exceed `i64::MAX`.

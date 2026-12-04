# Design Document: escrow_rs

## 1. Architecture Overview

`escrow_rs` is a pure, deterministic Rust library crate targeting the **Rust 2024 edition** (`edition = "2024"`). It implements an immutable, value-oriented integer-cent escrow ledger state machine with zero external runtime dependencies.

### Design Principles
- **Specification Primacy:** All public types, variants, fields, and function signatures match `spec.md` exactly.
- **Pure Functional Transitions:** `open_escrow` and `apply_escrow_event` take inputs by value or shared reference (`&EscrowLedger`, `&EscrowEvent`) and return `Result<EscrowLedger, EscrowError>`, leaving the input ledger untouched on both success and error paths.
- **Zero-Panic Library Code:** `src/lib.rs` strictly avoids `unwrap()`, `expect()`, `panic!()`, indexing that could panic, and unchecked arithmetic.
- **Strict Conservation of Principal:** All monetary values use `i64` cents. Every valid state transition preserves `principal_cents == held_cents + released_cents + refunded_cents` with `held_cents >= 0`, `released_cents >= 0`, and `refunded_cents >= 0`.

### Crate Layout
- `Cargo.toml` — Package manifest (`name = "escrow_rs"`, `edition = "2024"`, no external dependencies).
- `src/lib.rs` — All public types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`, `EscrowError`) and functions (`open_escrow`, `apply_escrow_event`), plus internal helper functions for payout/state transitions.
- `tests/escrow_test.rs` — Integration test suite verifying all user stories (US-1 through US-4), EARS requirements (REQ-1 through REQ-11), and acceptance scenarios.

---

## 2. Public API & Data Model

All public items are exported from the crate root (`src/lib.rs`).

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
    EscrowClosed,
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidAmount {
        action: ActionKind,
        amount_cents: i64,
        held_cents: i64,
    },
    ArithmeticOverflow,
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

### Error Trait Implementations
`EscrowError` implements `std::fmt::Display` and `std::error::Error` so callers can inspect structured variants or format human-readable diagnostics without panicking.

---

## 3. Algorithms & State Machine

### 3.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`
1. **Validate Principal (REQ-1):** If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
2. **Initialize Ledger (REQ-2):** Construct and return:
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

### 3.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`
The evaluation order is critical to satisfy idempotency across all states (REQ-3) before rejecting closed or invalid transitions:

1. **Idempotency Guard (REQ-3):**
   Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   If `true`, immediately return `Ok(ledger.clone())` regardless of `ledger.state` (`Funded`, `Frozen`, or `Closed`) and without validating `action` or `amount_cents`.

2. **Closed State Guard (REQ-4):**
   If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::EscrowClosed)`.

3. **Action Dispatch & Transition Validation:**
   Match `(ledger.state, event.action)`:

   | Current `state` | `action` | Amount Rule | Next `state` | Balance & Event Update |
   |---|---|---|---|---|
   | `Funded` | `Freeze` | `amount_cents == 0` (REQ-5) | `Frozen` (REQ-6) | Balances unchanged; push `event_id` |
   | `Frozen` | `Freeze` | Any | `Err(InvalidStateTransition)` (REQ-6) | — |
   | `Frozen` | `Unfreeze` | `amount_cents == 0` (REQ-5) | `Funded` (REQ-7) | Balances unchanged; push `event_id` |
   | `Funded` | `Unfreeze` | Any | `Err(InvalidStateTransition)` (REQ-7) | — |
   | `Frozen` | `Release` / `Refund` | Any | `Err(InvalidStateTransition)` (REQ-8) | — |
   | `Funded` | `Release` | `1 <= amount_cents <= held_cents` (REQ-9) | `Closed` if `new_held == 0` else `Funded` (REQ-10) | `held -= amount`; `released += amount`; push `event_id` |
   | `Funded` | `Refund` | `1 <= amount_cents <= held_cents` (REQ-9) | `Closed` if `new_held == 0` else `Funded` (REQ-10) | `held -= amount`; `refunded += amount`; push `event_id` |

   **Note on Validation Order for `Freeze`/`Unfreeze`:**
   Checking `event.amount_cents != 0` either before or during the `(state, action)` match returns `Err(EscrowError)` as required by REQ-5, REQ-6, and REQ-7. Specifically:
   - For `ActionKind::Freeze` or `ActionKind::Unfreeze`: if `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
   - Otherwise, check the state (`Funded` for `Freeze`, `Frozen` for `Unfreeze`), returning `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })` on mismatch.

4. **Checked Payout Helper (REQ-10, REQ-11):**
   A shared internal helper `apply_payout(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>` handles both `ActionKind::Release` and `ActionKind::Refund` uniformly to avoid duplicate logic:
   - Guard `ledger.state == EscrowState::Funded`; otherwise return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`.
   - Guard `event.amount_cents >= 1 && event.amount_cents <= ledger.held_cents`; otherwise return `Err(EscrowError::InvalidAmount { action: event.action, amount_cents: event.amount_cents, held_cents: ledger.held_cents })`.
   - Compute `new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`.
   - Compute `new_released` and `new_refunded` using `checked_add` on the target counter (`released_cents` for `Release`, `refunded_cents` for `Refund`).
   - Set `new_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
   - Clone `applied_event_ids`, push `event.event_id.clone()`, and return the new `EscrowLedger`.

---

## 4. Error Handling & Invariants

### Error Mapping
- **REQ-1:** `open_escrow(p)` with `p <= 0` -> `Err(EscrowError::InvalidPrincipal { principal_cents: p })`
- **REQ-4:** Non-duplicate event on `EscrowState::Closed` -> `Err(EscrowError::EscrowClosed)`
- **REQ-5:** `Freeze`/`Unfreeze` with `amount_cents != 0` -> `Err(EscrowError::InvalidAmount { ... })`
- **REQ-6:** `Freeze` when not `Funded` -> `Err(EscrowError::InvalidStateTransition { ... })`
- **REQ-7:** `Unfreeze` when not `Frozen` -> `Err(EscrowError::InvalidStateTransition { ... })`
- **REQ-8:** `Release`/`Refund` when `Frozen` -> `Err(EscrowError::InvalidStateTransition { ... })` (and when `Closed` -> `Err(EscrowError::EscrowClosed)`)
- **REQ-9:** `Release`/`Refund` when `Funded` with `amount_cents < 1` or `amount_cents > held_cents` -> `Err(EscrowError::InvalidAmount { ... })`
- **REQ-11:** Defensive `checked_add`/`checked_sub` overflow -> `Err(EscrowError::ArithmeticOverflow)` (unreachable for valid ledgers created via `open_escrow`, guaranteeing no panics even if a caller constructs an `EscrowLedger` struct literal directly).

### Conservation Invariant
By induction on `open_escrow` (where `held_cents == principal_cents`, `released_cents == 0`, `refunded_cents == 0`) and `apply_escrow_event` (where `Freeze`/`Unfreeze`/duplicate events leave balances unchanged, and `Release`/`Refund` subtract `amount_cents` from `held_cents` and add `amount_cents` to either `released_cents` or `refunded_cents`), the invariant:
```
principal_cents == held_cents + released_cents + refunded_cents
```
holds after every successful operation.

---

## 5. Verification Plan (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will cover:
1. **Creation (US-1, REQ-1, REQ-2):** Positive principals (`1`, `10000`, `i64::MAX`) succeed with expected initial fields; `0` and negative principals (`-1`, `-500`, `i64::MIN`) return `Err(EscrowError::InvalidPrincipal { .. })`.
2. **Partial & Full Payouts + Auto-Close (US-3, REQ-9, REQ-10, REQ-11):**
   - Partial `Release` followed by remaining `Refund` transitions `Funded -> Funded -> Closed`, conserving `principal_cents`.
   - Full single-step `Release` or `Refund` transitions directly `Funded -> Closed`.
3. **Idempotency Across All States (US-2, REQ-3):**
   - Replaying an already-applied `event_id` in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` without altering balances, `state`, or `applied_event_ids`.
4. **Closed State Rejection (REQ-4):**
   - New `event_id` for `Release`, `Refund`, `Freeze`, and `Unfreeze` on `Closed` ledger returns `Err(EscrowError::EscrowClosed)`.
5. **Freeze / Unfreeze Workflow (US-4, REQ-5, REQ-6, REQ-7, REQ-8):**
   - `Freeze` (`amount_cents: 0`) transitions `Funded -> Frozen`.
   - `Release`, `Refund`, and duplicate-action `Freeze` fail while `Frozen`.
   - `Unfreeze` (`amount_cents: 0`) transitions `Frozen -> Funded`, enabling subsequent payouts.
   - `Unfreeze` on `Funded` fails.
6. **Invalid Amounts (REQ-5, REQ-9):**
   - `Freeze` / `Unfreeze` with `amount_cents != 0` (`1`, `-1`) fail.
   - `Release` / `Refund` with `amount_cents <= 0` (`0`, `-10`) or `amount_cents > held_cents` fail without mutating the ledger.

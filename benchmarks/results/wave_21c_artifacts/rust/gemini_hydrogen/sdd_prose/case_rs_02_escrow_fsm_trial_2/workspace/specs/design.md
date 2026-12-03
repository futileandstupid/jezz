# Design Document: `escrow_rs`

## 1. Architecture & Crate Layout

`escrow_rs` is a pure-functional, deterministic, zero-dependency Rust 2024 library crate implementing an integer-cent escrow ledger state machine.

```text
escrow_rs/
├── Cargo.toml          # package name = "escrow_rs", edition = "2024"
├── src/
│   └── lib.rs          # Public types, state machine, error types, and core functions
└── tests/
    └── escrow_test.rs  # Integration test suite covering REQ-001..REQ-014 and scenarios
```

### Architectural Principles
- **Pure-Functional Transitions**: `open_escrow` constructs an initial `EscrowLedger`; `apply_escrow_event` borrows `&EscrowLedger` and `&EscrowEvent` and returns a new `Result<EscrowLedger, EscrowError>` without mutating the input ledger in place.
- **Exact Integer Arithmetic**: All monetary quantities use `i64` cents with checked arithmetic (`checked_add`, `checked_sub`). No floating-point types (`f32`, `f64`) are used anywhere.
- **Panic-Free Library Code**: `src/lib.rs` contains zero calls to `unwrap()`, `expect()`, `panic!()`, or unchecked indexing/arithmetic.
- **Single-Pass Control Flow**: `apply_escrow_event` enforces a strict evaluation order (idempotency -> terminal state -> action/state dispatch) using exhaustive `match` expressions.

---

## 2. Public API & Data Model

All public symbols reside at the crate root in `src/lib.rs`.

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
    ClosedEscrow,
    InvalidAmount,
    InvalidStateTransition,
    ArithmeticOverflow,
}
```

`EscrowError` also implements `std::fmt::Display` and `std::error::Error` for idiomatic Rust error propagation without panics.

### Public Function Signatures

```rust
pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

---

## 3. State Machine & Algorithms

### 3.1 State Transition Diagram

```text
                 Freeze (amount == 0)
  +--------+  ------------------------->  +--------+
  | Funded |                              | Frozen |
  +--------+  <-------------------------  +--------+
      |          Unfreeze (amount == 0)
      |
      | Release / Refund (1 <= amount <= held_cents)
      |   - if new held_cents > 0  -> remains Funded
      |   - if new held_cents == 0 -> transitions to Closed
      v
  +--------+
  | Closed |  (terminal for new event_ids; idempotent for duplicate event_ids)
  +--------+
```

### 3.2 `open_escrow(principal_cents: i64)`
1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal)` (REQ-001).
2. Construct and return `Ok(EscrowLedger)` (REQ-002):
   - `principal_cents`
   - `held_cents: principal_cents`
   - `released_cents: 0`
   - `refunded_cents: 0`
   - `state: EscrowState::Funded`
   - `applied_event_ids: Vec::new()`
3. Invariant check at initialization: `principal_cents == principal_cents + 0 + 0`.

### 3.3 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent)`
Evaluation proceeds in the following strict order:

1. **Idempotency Guard (REQ-003)**:
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If found, immediately return `Ok(ledger.clone())` regardless of `ledger.state` (`Funded`, `Frozen`, or `Closed`).
2. **Terminal State Guard (REQ-004)**:
   - If `ledger.state == EscrowState::Closed`, return `Err(EscrowError::ClosedEscrow)`.
3. **Action & State Dispatch**:
   Match on `(ledger.state, event.action)`:
   - **Control Actions (`Freeze`, `Unfreeze`)**:
     - Validate `event.amount_cents == 0`; otherwise return `Err(EscrowError::InvalidAmount)` (REQ-005).
     - `(EscrowState::Funded, ActionKind::Freeze)` -> clone ledger, set `state = EscrowState::Frozen`, push `event.event_id.clone()` to `applied_event_ids`, return `Ok(next)` (REQ-006).
     - `(EscrowState::Frozen, ActionKind::Unfreeze)` -> clone ledger, set `state = EscrowState::Funded`, push `event.event_id.clone()` to `applied_event_ids`, return `Ok(next)` (REQ-008).
     - `(EscrowState::Frozen, ActionKind::Freeze)` -> return `Err(EscrowError::InvalidStateTransition)` (REQ-007).
     - `(EscrowState::Funded, ActionKind::Unfreeze)` -> return `Err(EscrowError::InvalidStateTransition)` (REQ-009).
   - **Payout Actions (`Release`, `Refund`)**:
     - If `ledger.state != EscrowState::Funded` (i.e., `Frozen`), return `Err(EscrowError::InvalidStateTransition)` (REQ-010).
     - Validate `event.amount_cents >= 1 && event.amount_cents <= ledger.held_cents`; otherwise return `Err(EscrowError::InvalidAmount)` (REQ-011).
     - Use a shared helper `apply_payout(ledger, event)` to avoid duplicating logic between `Release` and `Refund`:
       - `new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`
       - For `Release`: `new_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`, `new_refunded = ledger.refunded_cents` (REQ-012).
       - For `Refund`: `new_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?`, `new_released = ledger.released_cents` (REQ-013).
       - `next_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
       - Clone `applied_event_ids` and push `event.event_id.clone()`.
       - Return `Ok(EscrowLedger { ... })`.

### 3.4 Principal Conservation Invariant (REQ-014)
Every valid transition preserves:
$$
\text{principal\_cents} = \text{held\_cents} + \text{released\_cents} + \text{refunded\_cents}
$$
- `open_escrow`: `P = P + 0 + 0`.
- `Freeze` / `Unfreeze` / idempotent replay: monetary fields are unchanged.
- `Release(a)` / `Refund(a)`: `held_cents` decreases by `a`, and exactly one of `released_cents` or `refunded_cents` increases by `a` using checked integer math.

---

## 4. Error Handling Behavior

| Condition | Returned Error |
| :--- | :--- |
| `open_escrow(p)` with `p <= 0` | `Err(EscrowError::InvalidPrincipal)` |
| Non-duplicate event on `Closed` ledger | `Err(EscrowError::ClosedEscrow)` |
| `Freeze` or `Unfreeze` with `amount_cents != 0` | `Err(EscrowError::InvalidAmount)` |
| `Release` or `Refund` with `amount_cents < 1` or `> held_cents` | `Err(EscrowError::InvalidAmount)` |
| `Freeze` when `Frozen`, `Unfreeze` when `Funded`, or `Release`/`Refund` when `Frozen` | `Err(EscrowError::InvalidStateTransition)` |
| Checked `i64` overflow/underflow (defensive guard) | `Err(EscrowError::ArithmeticOverflow)` |

---

## 5. Verification Strategy (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will import `escrow_rs::*` and verify:
1. `open_escrow` with valid positive principal (`10_000`) and invalid principals (`0`, `-500`, `i64::MIN`).
2. Partial `Release` followed by full `Refund` transitioning `Funded -> Funded -> Closed`, asserting field values and `principal_cents == held_cents + released_cents + refunded_cents` after every step.
3. `Freeze` (`amount == 0`) blocking `Release`/`Refund`, followed by `Unfreeze` (`amount == 0`) restoring `Funded` and allowing subsequent payouts.
4. Invalid control transitions (`Freeze` while `Frozen`, `Unfreeze` while `Funded`) and non-zero control amounts (`Freeze`/`Unfreeze` with `amount != 0`).
5. Out-of-bounds payout amounts (`0`, negative, `held_cents + 1`).
6. Idempotency: replaying a known `event_id` in `Funded`, `Frozen`, and `Closed` states returns the ledger unchanged.
7. Terminal rejection: any non-duplicate `event_id` on a `Closed` ledger returns `Err(EscrowError::ClosedEscrow)`.
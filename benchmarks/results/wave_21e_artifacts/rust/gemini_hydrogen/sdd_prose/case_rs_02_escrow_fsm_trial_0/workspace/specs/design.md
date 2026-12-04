# Design Document: `escrow_rs` Crate

## 1. Overview & Crate Architecture

The `escrow_rs` crate implements a pure, deterministic, integer-exact escrow state machine and ledger targeting **Rust 2024 edition**. All state transitions are pure functions that take an immutable `&EscrowLedger` (or initial principal) and return `Result<EscrowLedger, EscrowError>`, ensuring failed operations never mutate or corrupt ledger state.

### Crate Layout

```
escrow_rs/
├── Cargo.toml          # edition = "2024", no external dependencies required
├── src/
│   └── lib.rs          # Public types, error definitions, Display/Error impls, and state machine logic
└── tests/
    └── escrow_test.rs  # Integration tests covering REQ-1..REQ-12 and all acceptance scenarios
```

### Design Principles
- **Exact Integer Arithmetic:** All monetary values use `i64` cents. Checked arithmetic (`checked_sub`, `checked_add`) prevents overflow/underflow without panicking.
- **Principal Conservation:** Every valid ledger satisfies `held_cents + released_cents + refunded_cents == principal_cents`.
- **Zero-Panic Library Code:** `src/lib.rs` contains no `unwrap()`, `expect()`, `panic!()`, or unchecked indexing.
- **Pure Functional Transitions:** `apply_escrow_event` clones and returns a new `EscrowLedger` on success and leaves the caller's `&EscrowLedger` untouched on error.

---

## 2. Public API & Data Model (`src/lib.rs`)

All public types and functions are exported directly from the crate root (`src/lib.rs`):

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
    InvalidPrincipal(i64),
    EscrowClosed,
    EscrowFrozen,
    InvalidStateTransition {
        state: EscrowState,
        action: ActionKind,
    },
    InvalidAmount(i64),
    InsufficientHeldFunds {
        requested_cents: i64,
        held_cents: i64,
    },
}

pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>
```

### Trait Implementations for `EscrowError`
`EscrowError` derives `Debug, Clone, PartialEq, Eq` and manually implements `std::fmt::Display` and `std::error::Error`:
- `InvalidPrincipal(p)` -> `"invalid principal amount: {p} cents (must be > 0)"`
- `EscrowClosed` -> `"escrow is closed and cannot accept new events"`
- `EscrowFrozen` -> `"escrow is frozen and cannot process payouts"`
- `InvalidStateTransition { state, action }` -> `"invalid state transition: cannot apply {action:?} in state {state:?}"`
- `InvalidAmount(a)` -> `"invalid event amount: {a} cents"`
- `InsufficientHeldFunds { requested_cents, held_cents }` -> `"insufficient held funds: requested {requested_cents} cents, held {held_cents} cents"`

---

## 3. State Machine & Transition Matrix

```mermaid
stateDiagram-v2
    [*] --> Funded : open_escrow(principal > 0)
    Funded --> Frozen : Freeze (amount == 0)
    Frozen --> Funded : Unfreeze (amount == 0)
    Funded --> Funded : Release/Refund (1 <= amount < held)
    Funded --> Closed : Release/Refund (amount == held)
```

### Transition Table (Non-Duplicate `event_id`)

| Current `state` | `ActionKind` | Amount Constraint | Next `state` | Balance / Error Behavior |
| :--- | :--- | :--- | :--- | :--- |
| Any | Any (duplicate `event_id`) | Any | Unchanged | Returns `Ok(ledger.clone())` immediately (REQ-3) |
| `Closed` | Any | Any | N/A | `Err(EscrowError::EscrowClosed)` (REQ-4) |
| `Funded` | `Freeze` | `amount_cents == 0` | `Frozen` | Balances unchanged; `event_id` appended (REQ-6) |
| `Funded` | `Freeze` | `amount_cents != 0` | N/A | `Err(EscrowError::InvalidAmount(amount_cents))` (REQ-5) |
| `Funded` | `Unfreeze` | `amount_cents == 0` | N/A | `Err(EscrowError::InvalidStateTransition { state: Funded, action: Unfreeze })` (REQ-8) |
| `Frozen` | `Unfreeze` | `amount_cents == 0` | `Funded` | Balances unchanged; `event_id` appended (REQ-7) |
| `Frozen` | `Unfreeze` | `amount_cents != 0` | N/A | `Err(EscrowError::InvalidAmount(amount_cents))` (REQ-5) |
| `Frozen` | `Freeze` | `amount_cents == 0` | N/A | `Err(EscrowError::InvalidStateTransition { state: Frozen, action: Freeze })` (REQ-8) |
| `Frozen` | `Release` / `Refund` | Any | N/A | `Err(EscrowError::EscrowFrozen)` (REQ-9) |
| `Funded` | `Release` / `Refund` | `amount_cents < 1` | N/A | `Err(EscrowError::InvalidAmount(amount_cents))` (REQ-10) |
| `Funded` | `Release` / `Refund` | `amount_cents > held_cents` | N/A | `Err(EscrowError::InsufficientHeldFunds { requested_cents, held_cents })` (REQ-10) |
| `Funded` | `Release` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `held -= amount`, `released += amount`, `event_id` appended (REQ-11) |
| `Funded` | `Refund` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `held -= amount`, `refunded += amount`, `event_id` appended (REQ-11) |

---

## 4. Algorithms & Control Flow

### 4.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`
1. Validate `principal_cents > 0`. If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal(principal_cents))`.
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

### 4.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`
The function evaluates checks in a strict, deterministic order:

1. **Idempotency Check (REQ-3):**
   ```rust
   if ledger.applied_event_ids.iter().any(|id| id == &event.event_id) {
       return Ok(ledger.clone());
   }
   ```
   This runs *before* any state or amount validation so replaying an already-applied event in `Funded`, `Frozen`, or `Closed` always returns `Ok(ledger.clone())`.

2. **Closed State Guard (REQ-4):**
   ```rust
   if ledger.state == EscrowState::Closed {
       return Err(EscrowError::EscrowClosed);
   }
   ```

3. **Action Dispatch:**
   - **`ActionKind::Freeze` / `ActionKind::Unfreeze` (REQ-5, REQ-6, REQ-7, REQ-8):**
     1. If `event.amount_cents != 0`, return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
     2. Determine target state via `(ledger.state, event.action)`:
        - `(EscrowState::Funded, ActionKind::Freeze)` => `EscrowState::Frozen`
        - `(EscrowState::Frozen, ActionKind::Unfreeze)` => `EscrowState::Funded`
        - Any other pair => `return Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })`.
     3. Clone `ledger`, update `state`, push `event.event_id.clone()` to `applied_event_ids`, and return `Ok(next)`.

   - **`ActionKind::Release` / `ActionKind::Refund` (REQ-9, REQ-10, REQ-11, REQ-12):**
     1. If `ledger.state == EscrowState::Frozen`, return `Err(EscrowError::EscrowFrozen)`.
     2. If `event.amount_cents < 1`, return `Err(EscrowError::InvalidAmount(event.amount_cents))`.
     3. If `event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InsufficientHeldFunds { requested_cents: event.amount_cents, held_cents: ledger.held_cents })`.
     4. Compute updated balances using checked arithmetic (extracted into a small private helper `apply_payout` to avoid duplicating logic between `Release` and `Refund`):
        - `new_held = ledger.held_cents.checked_sub(event.amount_cents)` (returns `InvalidAmount` / `InsufficientHeldFunds` on overflow, never panics).
        - Update `released_cents` (for `Release`) or `refunded_cents` (for `Refund`) via `checked_add(event.amount_cents)`.
        - `new_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded }`.
        - Append `event.event_id.clone()` to `applied_event_ids` and return `Ok(next)`.

---

## 5. Error Handling & Invariants

- **No Panics:** Checked arithmetic (`checked_add`, `checked_sub`) is used for all balance updates. No `unwrap()`, `expect()`, or `panic!()` calls exist in `src/lib.rs`.
- **Conservation of Principal (REQ-12):**
  - At `open_escrow`: `held + released + refunded = principal + 0 + 0 = principal`.
  - On `Freeze` / `Unfreeze`: balances are untouched.
  - On `Release(a)`: `(held - a) + (released + a) + refunded = principal`.
  - On `Refund(a)`: `(held - a) + released + (refunded + a) = principal`.
- **Immutability on Error:** All error paths return `Err(EscrowError::...)` prior to mutating any cloned ledger.

---

## 6. Verification Plan (`tests/escrow_test.rs`)

Integration tests in `tests/escrow_test.rs` will verify:
1. **REQ-1 & REQ-2:** `open_escrow` with positive, zero, and negative principals.
2. **REQ-3:** Duplicate `event_id` replay in `Funded`, `Frozen`, and `Closed` states returns `Ok(ledger.clone())` without double-counting.
3. **REQ-4:** Non-duplicate events on `Closed` escrow return `Err(EscrowError::EscrowClosed)`.
4. **REQ-5, REQ-6, REQ-7, REQ-8:** `Freeze` and `Unfreeze` transitions, non-zero amount rejection (`InvalidAmount`), and invalid state transitions (`InvalidStateTransition`).
5. **REQ-9 & REQ-10:** Payouts rejected in `Frozen` (`EscrowFrozen`) and `Closed` (`EscrowClosed`), plus bounds checks (`amount_cents <= 0` -> `InvalidAmount`, `amount_cents > held_cents` -> `InsufficientHeldFunds`).
6. **REQ-11 & REQ-12:** Partial `Release` + `Refund` sequences, exact auto-close when `held_cents == 0`, principal conservation assertion after every step, and `Display` / `std::error::Error` trait conformance for `EscrowError`.
# Design Document: `escrow_rs` — Deterministic Integer-Cent Escrow Ledger

## 1. Architecture & Crate Layout

`escrow_rs` is a pure, zero-dependency Rust 2024 edition library crate implementing an immutable, deterministic escrow state machine. All state transitions are pure functions that borrow the current `EscrowLedger` and `EscrowEvent` and return a new `EscrowLedger` wrapped in `Result<EscrowLedger, EscrowError>`.

### Directory Structure

```
escrow_rs/
├── Cargo.toml              # Crate manifest (edition = "2024", no external dependencies)
├── src/
│   └── lib.rs              # Public domain types, EscrowError, Display/Error impls, pure transition functions
└── tests/
    └── escrow_test.rs      # Integration test suite covering REQ-001 through REQ-015
```

### Design Principles
- **Immutability & Purity**: Neither `open_escrow` nor `apply_escrow_event` mutates inputs, performs I/O, or relies on ambient state (clocks, RNG, globals).
- **Panic-Free Library Code**: `src/lib.rs` contains zero calls to `unwrap()`, `expect()`, `panic!`, `unreachable!`, or unchecked arithmetic operators (`+`, `-`) on monetary balances.
- **Exact Integer-Cent Accounting**: All monetary values are represented as signed 64-bit integer cents (`i64`) with checked arithmetic (`checked_add`, `checked_sub`). No floating-point types (`f32`/`f64`) are used anywhere in the crate.
- **Zero External Dependencies**: Relies solely on the Rust standard library (`std::fmt`, `std::error::Error`), ensuring fast compilation and minimal supply-chain surface.

---

## 2. Exact Public API Definitions

All public items are exported directly at the crate root in `src/lib.rs`.

### 2.1 Domain Enums and Structs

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
```

### 2.2 Error Type & Trait Implementations

```rust
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EscrowError {
    InvalidPrincipal { principal_cents: i64 },
    EscrowClosed,
    InvalidStateTransition { state: EscrowState, action: ActionKind },
    NonZeroAdministrativeAmount { action: ActionKind, amount_cents: i64 },
    InvalidPayoutAmount { amount_cents: i64, held_cents: i64 },
    ArithmeticOverflow,
}
```

`EscrowError` implements:
- `std::fmt::Display` — formats clear, human-readable diagnostic messages including relevant field values (e.g., principal amount, state/action pair, amount vs. held balance).
- `std::error::Error` — default implementation enabling interoperability with standard Rust error handling.

### 2.3 Public Functions

```rust
pub fn open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>;

pub fn apply_escrow_event(
    ledger: &EscrowLedger,
    event: &EscrowEvent,
) -> Result<EscrowLedger, EscrowError>;
```

---

## 3. State Machine & Transition Matrix

### 3.1 Lifecycle States
- **`Funded`**: Active escrow holding positive funds (`held_cents > 0`). Accepts `Release`, `Refund`, and `Freeze`.
- **`Frozen`**: Disputed/held escrow. Payouts (`Release`, `Refund`) are blocked. Accepts only `Unfreeze`.
- **`Closed`**: Terminal state entered automatically when `held_cents` reaches `0`. Rejects all new (unseen) events with `EscrowError::EscrowClosed`. Duplicate `event_id` replays still return `Ok(ledger.clone())`.

### 3.2 Transition Table (for unseen `event_id`)

| Current State | Action | Precondition | Next State | Result |
|---|---|---|---|---|
| `Closed` | Any | — | `Closed` | `Err(EscrowClosed)` |
| `Funded` | `Freeze` | `amount_cents != 0` | — | `Err(NonZeroAdministrativeAmount)` |
| `Funded` | `Freeze` | `amount_cents == 0` | `Frozen` | `Ok(new_ledger)` (balances unchanged) |
| `Funded` | `Unfreeze` | `amount_cents != 0` | — | `Err(NonZeroAdministrativeAmount)` |
| `Funded` | `Unfreeze` | `amount_cents == 0` | — | `Err(InvalidStateTransition { Funded, Unfreeze })` |
| `Funded` | `Release` | `amount_cents < 1 \|\| amount_cents > held_cents` | — | `Err(InvalidPayoutAmount)` |
| `Funded` | `Release` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `Ok(new_ledger)` (`held -= amt`, `released += amt`) |
| `Funded` | `Refund` | `amount_cents < 1 \|\| amount_cents > held_cents` | — | `Err(InvalidPayoutAmount)` |
| `Funded` | `Refund` | `1 <= amount_cents <= held_cents` | `Closed` if `new_held == 0` else `Funded` | `Ok(new_ledger)` (`held -= amt`, `refunded += amt`) |
| `Frozen` | `Unfreeze` | `amount_cents != 0` | — | `Err(NonZeroAdministrativeAmount)` |
| `Frozen` | `Unfreeze` | `amount_cents == 0` | `Funded` | `Ok(new_ledger)` (balances unchanged) |
| `Frozen` | `Freeze` | `amount_cents != 0` | — | `Err(NonZeroAdministrativeAmount)` |
| `Frozen` | `Freeze` | `amount_cents == 0` | — | `Err(InvalidStateTransition { Frozen, Freeze })` |
| `Frozen` | `Release` / `Refund` | — | — | `Err(InvalidStateTransition { Frozen, action })` |

---

## 4. Algorithms & Control Flow

### 4.1 `open_escrow(principal_cents: i64) -> Result<EscrowLedger, EscrowError>`

1. **Validate principal** (REQ-001):
   - If `principal_cents <= 0`, return `Err(EscrowError::InvalidPrincipal { principal_cents })`.
2. **Construct initial ledger** (REQ-002):
   - Return `Ok(EscrowLedger { principal_cents, held_cents: principal_cents, released_cents: 0, refunded_cents: 0, state: EscrowState::Funded, applied_event_ids: Vec::new() })`.

**Complexity**: $O(1)$ time and space.

### 4.2 `apply_escrow_event(ledger: &EscrowLedger, event: &EscrowEvent) -> Result<EscrowLedger, EscrowError>`

Validation and execution follow a strict, deterministic precedence order:

1. **Idempotency Check** (REQ-003):
   - Check `ledger.applied_event_ids.iter().any(|id| id == &event.event_id)`.
   - If found, immediately return `Ok(ledger.clone())` without inspecting `ledger.state`, `event.action`, or `event.amount_cents`.

2. **Terminal Closed State Check** (REQ-004):
   - If `ledger.state == EscrowState::Closed`, immediately return `Err(EscrowError::EscrowClosed)`.

3. **Action Dispatch**:
   - **Administrative Actions (`ActionKind::Freeze` | `ActionKind::Unfreeze`)**:
     - Delegate to internal helper `apply_administrative_event(ledger, event)`:
       1. If `event.amount_cents != 0`, return `Err(EscrowError::NonZeroAdministrativeAmount { action: event.action, amount_cents: event.amount_cents })` (REQ-005).
       2. Match `(ledger.state, event.action)`:
          - `(EscrowState::Funded, ActionKind::Freeze)` => `next_state = EscrowState::Frozen` (REQ-006).
          - `(EscrowState::Frozen, ActionKind::Unfreeze)` => `next_state = EscrowState::Funded` (REQ-008).
          - Otherwise => return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })` (REQ-007, REQ-009).
       3. Clone `ledger`, set `state = next_state`, push `event.event_id.clone()` onto `applied_event_ids`, and return `Ok(next_ledger)`.

   - **Payout Actions (`ActionKind::Release` | `ActionKind::Refund`)**:
     - Delegate to internal helper `apply_payout_event(ledger, event)`:
       1. If `ledger.state != EscrowState::Funded` (i.e., `EscrowState::Frozen`), return `Err(EscrowError::InvalidStateTransition { state: ledger.state, action: event.action })` (REQ-010).
       2. If `event.amount_cents < 1 || event.amount_cents > ledger.held_cents`, return `Err(EscrowError::InvalidPayoutAmount { amount_cents: event.amount_cents, held_cents: ledger.held_cents })` (REQ-011).
       3. Compute checked balances (REQ-014, REQ-015):
          - `let new_held = ledger.held_cents.checked_sub(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
          - For `ActionKind::Release` (REQ-012):
            - `let new_released = ledger.released_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
            - `let new_refunded = ledger.refunded_cents;`
          - For `ActionKind::Refund` (REQ-013):
            - `let new_refunded = ledger.refunded_cents.checked_add(event.amount_cents).ok_or(EscrowError::ArithmeticOverflow)?;`
            - `let new_released = ledger.released_cents;`
       4. Determine next state:
          - `let next_state = if new_held == 0 { EscrowState::Closed } else { EscrowState::Funded };`
       5. Clone `ledger.applied_event_ids`, push `event.event_id.clone()`, and return `Ok(EscrowLedger { principal_cents: ledger.principal_cents, held_cents: new_held, released_cents: new_released, refunded_cents: new_refunded, state: next_state, applied_event_ids })`.

**Complexity**: $O(n)$ time and space where $n = \text{applied\_event\_ids.len()}$ (linear scan for idempotency check and `Vec<String>` clone for immutability).

---

## 5. Error Handling & Conservation Invariants

### 5.1 Conservation of Principal Invariant (REQ-014)

For every ledger created by `open_escrow` and evolved via `apply_escrow_event`, the invariant:

$$\text{held\_cents} + \text{released\_cents} + \text{refunded\_cents} = \text{principal\_cents}$$

holds by structural induction:
- **Base case (`open_escrow`)**: `held_cents = principal_cents`, `released_cents = 0`, `refunded_cents = 0` $\implies \text{principal\_cents} + 0 + 0 = \text{principal\_cents}$.
- **Idempotent replay**: Ledger is cloned unchanged; invariant preserved.
- **Freeze / Unfreeze**: Balances are untouched; invariant preserved.
- **Release**: `held_cents` decreases by `a` and `released_cents` increases by `a` (`1 <= a <= held_cents`); sum changes by `-a + a = 0`.
- **Refund**: `held_cents` decreases by `a` and `refunded_cents` increases by `a` (`1 <= a <= held_cents`); sum changes by `-a + a = 0`.

Additionally, `held_cents >= 0`, `released_cents >= 0`, `refunded_cents >= 0`, and `state == EscrowState::Closed` iff `held_cents == 0`.

### 5.2 Arithmetic Overflow Protection (REQ-015)

Although a ledger created via `open_escrow` cannot overflow during valid payouts (since `released_cents + refunded_cents <= principal_cents <= i64::MAX`), `EscrowLedger` has `pub` fields, meaning external callers could construct a synthetic `EscrowLedger` with `released_cents = i64::MAX` and `held_cents = 10`. Using `checked_sub` and `checked_add` with `.ok_or(EscrowError::ArithmeticOverflow)?` guarantees that even corrupted or synthetic inputs never panic or wrap silently.

### 5.3 `Display` Formatting for `EscrowError`

Each `EscrowError` variant produces a concise, deterministic message:
- `InvalidPrincipal { principal_cents }` => `"invalid principal amount: {principal_cents} cents (must be positive)"`
- `EscrowClosed` => `"escrow is already closed"`
- `InvalidStateTransition { state, action }` => `"invalid state transition: cannot apply {action:?} in state {state:?}"`
- `NonZeroAdministrativeAmount { action, amount_cents }` => `"administrative action {action:?} requires 0 cents, got {amount_cents}"`
- `InvalidPayoutAmount { amount_cents, held_cents }` => `"invalid payout amount: {amount_cents} cents (held: {held_cents} cents)"`
- `ArithmeticOverflow` => `"arithmetic overflow during escrow calculation"`

---

## 6. Verification & Testing Strategy

Integration tests live in `tests/escrow_test.rs` and exercise only the public API of `escrow_rs`.

### Test Coverage Matrix

| Test Area | Requirements Covered | Key Cases |
|---|---|---|
| Opening escrow | REQ-001, REQ-002 | Valid positive principal (`1`, `10_000`, `i64::MAX`); reject `0`, `-1`, `i64::MIN` |
| Release & Refund flows | REQ-012, REQ-013, REQ-014 | Partial release, partial refund, mixed release+refund summing to full principal, full single-shot release/refund transitioning to `Closed` |
| Payout validation | REQ-011 | Reject `0`, `-10`, `held_cents + 1` for both `Release` and `Refund` |
| Freeze & Unfreeze | REQ-005, REQ-006, REQ-007, REQ-008, REQ-009, REQ-010 | Freeze from `Funded`, block `Release`/`Refund`/`Freeze` while `Frozen`, reject `Unfreeze` from `Funded`, reject non-zero amounts (`1`, `-1`) on both `Funded` and `Frozen`, `Unfreeze` back to `Funded` and resume payouts |
| Idempotency | REQ-003 | Replay applied `event_id` in `Funded`, `Frozen`, and `Closed` states (including with different action/amount payloads) returns unchanged clone |
| Closed enforcement | REQ-004 | Reject any new `event_id` across all 4 `ActionKind` variants on a `Closed` ledger with `EscrowError::EscrowClosed` |
| Overflow & Error traits | REQ-015 | Synthetic `EscrowLedger` triggering `checked_add` overflow returns `Err(EscrowError::ArithmeticOverflow)`; verify `Display` and `std::error::Error` implementations on all error variants |
| Conservation invariant | REQ-014 | Assert `held_cents + released_cents + refunded_cents == principal_cents` after every single transition in multi-step sequences |

# Escrow Ledger Design (`design.md`)

## 1. Architecture & Module Layout

The escrow ledger is implemented as a pure, immutable, zero-dependency functional state machine in Node-native TypeScript (`erasableSyntaxOnly` compliant).

### 1.1 File Structure

- `src/escrow.ts`: Public types, interfaces, action dispatch table, validation helpers, and exported functions (`openEscrow`, `applyEscrowEvent`).
- `tests/escrow.test.ts`: Comprehensive `node:test` and `node:assert/strict` unit test suite verifying all functional requirements (`REQ-01`–`REQ-14`), invariants, edge cases, and error paths.

### 1.2 Architectural Principles

- **Node-Native TypeScript (`erasableSyntaxOnly`)**: Uses union types (`EscrowState`, `ActionKind`), `interface` declarations with `readonly` properties, explicit parameter/return annotations, and zero `any`, `enum`, or `namespace` constructs.
- **Pure & Immutable Transitions**: Neither `openEscrow` nor `applyEscrowEvent` mutates inputs or holds module-level mutable state. Every state-changing transition allocates a new `EscrowLedger` object and a new `appliedEventIds` array.
- **Exact `bigint` Arithmetic**: All monetary quantities and comparisons use `bigint` literals (`0n`, `1n`) and operators (`+`, `-`, `<`, `>`, `<=`, `===`) exclusively.
- **Table-Driven Action Dispatch**: Event handling is dispatched through a `Readonly<Record<ActionKind, ActionHandler>>` lookup table rather than an `if`/`else if` chain.

---

## 2. Exact Public API Contract (`src/escrow.ts`)

The module exports the exact types, interfaces, and functions defined in `spec.md`:

```ts
export type EscrowState = 'funded' | 'frozen' | 'closed';

export type ActionKind = 'release' | 'refund' | 'freeze' | 'unfreeze';

export interface EscrowEvent {
  readonly eventId: string;
  readonly action: ActionKind;
  readonly amountCents: bigint;
}

export interface EscrowLedger {
  readonly principalCents: bigint;
  readonly heldCents: bigint;
  readonly releasedCents: bigint;
  readonly refundedCents: bigint;
  readonly state: EscrowState;
  readonly appliedEventIds: readonly string[];
}

export function openEscrow(principalCents: bigint): EscrowLedger;

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger;
```

---

## 3. State Machine & Transitions

```mermaid
stateDiagram-v2
    [*] --> funded : openEscrow(principalCents > 0n)
    funded --> funded : release / refund (1n <= amount < heldCents)
    funded --> closed : release / refund (amount === heldCents)
    funded --> frozen : freeze (amountCents === 0n)
    frozen --> funded : unfreeze (amountCents === 0n)
    funded --> funded : duplicate eventId (no-op)
    frozen --> frozen : duplicate eventId (no-op)
    closed --> closed : duplicate eventId (no-op)
```

### Transition Summary Table

| Current State | Action | Preconditions (Non-Duplicate `eventId`) | Next State | Balance Effect |
| --- | --- | --- | --- | --- |
| *(init)* | `openEscrow` | `principalCents > 0n` | `'funded'` | `held = principal`, `released = 0n`, `refunded = 0n` |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `nextHeld === 0n`, else `'funded'` | `held -= amount`, `released += amount` |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `nextHeld === 0n`, else `'funded'` | `held -= amount`, `refunded += amount` |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` | Unchanged |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` | Unchanged |
| *Any* | *Any* | `appliedEventIds.includes(event.eventId)` | Unchanged | Unchanged (returns `ledger` as-is) |

---

## 4. Internal Design & Algorithms

### 4.1 Internal Types and Dispatch Table

To keep control flow cohesive and extensible without long `if`/`else if` chains, `src/escrow.ts` defines an internal `ActionHandler` function type and a lookup table keyed by `ActionKind`:

```ts
type ActionHandler = (
  ledger: EscrowLedger,
  event: EscrowEvent,
) => EscrowLedger;

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};
```

### 4.2 Internal Helpers

1. **`validateMonetaryAction(ledger: EscrowLedger, event: EscrowEvent): bigint`**
   - Asserts `ledger.state === 'funded'`; otherwise throws `new Error(...)` describing the invalid state (`'frozen'` or `'closed'`) for `event.action`.
   - Asserts `event.amountCents >= 1n && event.amountCents <= ledger.heldCents`; otherwise throws `new Error(...)` describing the out-of-range amount relative to `ledger.heldCents`.
   - Returns `ledger.heldCents - event.amountCents` (`nextHeldCents`).

2. **`resolvePostDisbursementState(nextHeldCents: bigint): EscrowState`**
   - Returns `nextHeldCents === 0n ? 'closed' : 'funded'`.
   - Guarantees the closed-state bijection (`state === 'closed' <=> heldCents === 0n`).

3. **`applyStatusTransition(ledger: EscrowLedger, event: EscrowEvent, requiredState: EscrowState, targetState: EscrowState): EscrowLedger`**
   - Asserts `event.amountCents === 0n`; otherwise throws `new Error(...)` indicating that `event.action` requires `amountCents` of `0n`.
   - Asserts `ledger.state === requiredState`; otherwise throws `new Error(...)` indicating that `event.action` is only valid in `requiredState`.
   - Returns a new `EscrowLedger` copying all cent balances, setting `state: targetState`, and setting `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.

### 4.3 `openEscrow(principalCents: bigint): EscrowLedger`

1. Check `if (principalCents <= 0n)`. If true, throw `new Error(\`Escrow principalCents must be greater than 0n, received \${principalCents}n\`)` (`REQ-02`).
2. Return the initial immutable `EscrowLedger` (`REQ-01`):
   ```ts
   return {
     principalCents,
     heldCents: principalCents,
     releasedCents: 0n,
     refundedCents: 0n,
     state: 'funded',
     appliedEventIds: [],
   };
   ```

### 4.4 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`

1. **Idempotency Gate (Executed First — `REQ-03`)**:
   - Check `if (ledger.appliedEventIds.includes(event.eventId))`.
   - If true, immediately `return ledger` unchanged without throwing, regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`) or `event` payload.
2. **Safe Dispatch Lookup**:
   - Verify `Object.hasOwn(ACTION_HANDLERS, event.action)` so prototype property names cannot be dispatched.
   - If false, throw `new Error(\`Unsupported escrow action: \${String(event.action)}\`)`.
3. **Execute Action Handler**:
   - **`handleRelease(ledger, event)` (`REQ-10`, `REQ-11`, `REQ-12`, `REQ-14`)**:
     - `const nextHeldCents = validateMonetaryAction(ledger, event);`
     - Return new `EscrowLedger` with `heldCents: nextHeldCents`, `releasedCents: ledger.releasedCents + event.amountCents`, unchanged `principalCents` and `refundedCents`, `state: resolvePostDisbursementState(nextHeldCents)`, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.
   - **`handleRefund(ledger, event)` (`REQ-10`, `REQ-11`, `REQ-13`, `REQ-14`)**:
     - `const nextHeldCents = validateMonetaryAction(ledger, event);`
     - Return new `EscrowLedger` with `heldCents: nextHeldCents`, `refundedCents: ledger.refundedCents + event.amountCents`, unchanged `principalCents` and `releasedCents`, `state: resolvePostDisbursementState(nextHeldCents)`, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.
   - **`handleFreeze(ledger, event)` (`REQ-04`, `REQ-06`, `REQ-07`, `REQ-14`)**:
     - `return applyStatusTransition(ledger, event, 'funded', 'frozen');`
   - **`handleUnfreeze(ledger, event)` (`REQ-05`, `REQ-08`, `REQ-09`, `REQ-14`)**:
     - `return applyStatusTransition(ledger, event, 'frozen', 'funded');`

---

## 5. Invariant Guarantees

1. **Conservation of Principal (`heldCents + releasedCents + refundedCents === principalCents`)**:
   - *Base case*: `openEscrow(P)` sets `P + 0n + 0n === P` with `P > 0n`.
   - *Inductive step*:
     - `release(a)`: `(held - a) + (released + a) + refunded === held + released + refunded === P`.
     - `refund(a)`: `(held - a) + released + (refunded + a) === held + released + refunded === P`.
     - `freeze` / `unfreeze` / duplicate `eventId`: balances are unchanged.
   - Bounds `1n <= a <= heldCents` guarantee `heldCents >= 0n`, `releasedCents >= 0n`, and `refundedCents >= 0n`.
2. **Closed-State Bijection (`state === 'closed' <=> heldCents === 0n`)**:
   - `openEscrow` enforces `principalCents > 0n` (`heldCents > 0n`) and sets `state: 'funded'`.
   - `freeze` and `unfreeze` only transition between `'funded'` and `'frozen'` without modifying `heldCents`.
   - `release` and `refund` set `state: 'closed'` if and only if `nextHeldCents === 0n`; once `'closed'`, all non-duplicate actions throw.
3. **Immutability**:
   - Every state-modifying path constructs a new object literal and a new `appliedEventIds` array via spread (`[...ledger.appliedEventIds, event.eventId]`). The input `ledger` and its `appliedEventIds` array are never mutated.

---

## 6. Error-Handling Matrix

All invalid inputs and disallowed state transitions throw a standard `Error` with a descriptive message containing the offending action, state, or amount. No errors are silently swallowed.

| Requirement | Function | Condition | Behavior |
| --- | --- | --- | --- |
| `REQ-02` | `openEscrow` | `principalCents <= 0n` | Throws `Error` (principal must be `> 0n`) |
| `REQ-03` | `applyEscrowEvent` | `ledger.appliedEventIds.includes(event.eventId)` | **Does not throw**; returns `ledger` unchanged in any state |
| `REQ-04` | `applyEscrowEvent` | Non-duplicate `'freeze'` with `amountCents !== 0n` | Throws `Error` (freeze requires `0n` amount) |
| `REQ-05` | `applyEscrowEvent` | Non-duplicate `'unfreeze'` with `amountCents !== 0n` | Throws `Error` (unfreeze requires `0n` amount) |
| `REQ-07` | `applyEscrowEvent` | Non-duplicate `'freeze'` when `ledger.state !== 'funded'` | Throws `Error` (cannot freeze from `'frozen'` or `'closed'`) |
| `REQ-09` | `applyEscrowEvent` | Non-duplicate `'unfreeze'` when `ledger.state !== 'frozen'` | Throws `Error` (cannot unfreeze from `'funded'` or `'closed'`) |
| `REQ-10` | `applyEscrowEvent` | Non-duplicate `'release'` or `'refund'` when `ledger.state !== 'funded'` | Throws `Error` (cannot disburse from `'frozen'` or `'closed'`) |
| `REQ-11` | `applyEscrowEvent` | Non-duplicate `'release'` or `'refund'` with `amountCents < 1n` or `amountCents > ledger.heldCents` | Throws `Error` (amount out of `[1n, heldCents]` range) |
| Defensive | `applyEscrowEvent` | Unknown runtime `event.action` not an own key of `ACTION_HANDLERS` | Throws `Error` (unsupported action) |

---

## 7. Verification Strategy (`tests/escrow.test.ts`)

Unit tests use `node:test` (`describe`, `it`) and `node:assert/strict` importing from `../src/escrow.ts`. Test suites cover:

1. **`openEscrow`**:
   - Valid positive principal (`10000n`, `1n`, and large `bigint` exceeding `Number.MAX_SAFE_INTEGER`) initializes `'funded'` ledger with empty `appliedEventIds`.
   - Non-positive principals (`0n`, `-1n`, `-500n`) throw descriptive `Error`s.
2. **`release` & `refund` flows**:
   - Partial release keeps state `'funded'` and updates `heldCents` and `releasedCents`.
   - Full release transitions state to `'closed'` with `heldCents === 0n`.
   - Partial refund keeps state `'funded'` and updates `heldCents` and `refundedCents`.
   - Combined partial release followed by refund of remaining balance closes the escrow and conserves `principalCents`.
   - Out-of-range amounts (`0n`, `-10n`, `heldCents + 1n`) throw descriptive `Error`s for both `'release'` and `'refund'`.
3. **`freeze` & `unfreeze` flows**:
   - Freezing a `'funded'` ledger with `0n` transitions to `'frozen'` without altering balances.
   - Applying new `'release'` or `'refund'` while `'frozen'` throws.
   - Unfreezing a `'frozen'` ledger with `0n` transitions back to `'funded'`, enabling subsequent `'release'` and `'refund'`.
   - Non-zero `amountCents` (`1n`, `-1n`) on `'freeze'` or `'unfreeze'` throws.
   - Invalid state transitions (`'freeze'` when `'frozen'` or `'closed'`; `'unfreeze'` when `'funded'` or `'closed'`; `'release'`/`'refund'` when `'closed'`) throw.
4. **Idempotency (`REQ-03`)**:
   - Replaying an already-applied `eventId` returns the ledger unchanged without throwing in `'funded'`, `'frozen'`, and `'closed'` states, without duplicating the `eventId` in `appliedEventIds`.
5. **Immutability & Conservation (`REQ-14`)**:
   - Applying events does not mutate prior `EscrowLedger` fields or prior `appliedEventIds` arrays.
   - Conservation invariant (`heldCents + releasedCents + refundedCents === principalCents`) and closed-state bijection (`state === 'closed' <=> heldCents === 0n`) are asserted across multi-step sequences including large `bigint` values.

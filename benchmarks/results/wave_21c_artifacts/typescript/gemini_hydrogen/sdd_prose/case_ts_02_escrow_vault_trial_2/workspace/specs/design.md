# design.md
# Escrow Ledger Architectural Design

## 1. Overview & Runtime Constraints

This document defines the technical design for the **Escrow Ledger** module (`src/escrow.ts`) and its verification suite (`tests/escrow.test.ts`).

### Runtime & TypeScript Constraints
- **Node-native TypeScript (`erasableSyntaxOnly`)**: All syntax must be directly erasable by Node's native TypeScript type-stripping runtime (no `enum`, no `namespace`, no parameter properties).
- **Strict Type Safety**: Explicit parameter and return type annotations on all functions and helpers; `readonly` properties on all interfaces and arrays; zero usage of `any`.
- **Exact Integer Arithmetic**: All monetary values use `bigint` (`0n`, `1n`, etc.) to guarantee exact cent conservation without floating-point rounding.
- **Immutability**: `EscrowLedger` instances and their `appliedEventIds` arrays are never mutated in place; state transitions always return a new `EscrowLedger` object.
- **Testing Framework**: `node:test` with `node:assert/strict` under `tests/escrow.test.ts`.

---

## 2. Module Architecture

```text
src/
  escrow.ts          # Public types, state transition handlers, openEscrow, applyEscrowEvent
tests/
  escrow.test.ts     # node:test unit & scenario test suite
```

### Design Principles
- **Single Responsibility**: `src/escrow.ts` encapsulates only escrow ledger initialization, validation, and state transition logic.
- **Table-Driven Dispatch**: Action handling is dispatched through a `Record<ActionKind, ActionHandler>` lookup table rather than long `if/else` chains.
- **Shared Disbursement Helper**: `'release'` and `'refund'` share a parameterized helper for state validation, bounds checking, `heldCents` deduction, auto-close evaluation, and `appliedEventIds` appending.

---

## 3. Public API & Type Definitions (`src/escrow.ts`)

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

export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger;
```

---

## 4. State Machine & Transition Model

```text
                 freeze (amountCents === 0n)
  +----------+  ----------------------------->  +----------+
  |  funded  |                                  |  frozen  |
  +----------+  <-----------------------------  +----------+
       |         unfreeze (amountCents === 0n)
       |
       | release / refund (1n <= amountCents <= heldCents)
       | when nextHeldCents === 0n
       v
  +----------+
  |  closed  |  (terminal state for all new eventIds)
  +----------+
```

### State Transition Table

| Current `state` | `action` | Amount Constraint | Next `state` | Accounting Effect |
| --- | --- | --- | --- | --- |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` | Balances unchanged; `eventId` appended |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` | Balances unchanged; `eventId` appended |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `nextHeld === 0n`, else `'funded'` | `heldCents -= amount`, `releasedCents += amount`, `eventId` appended |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `nextHeld === 0n`, else `'funded'` | `heldCents -= amount`, `refundedCents += amount`, `eventId` appended |
| `'closed'` | any new `eventId` | N/A | Error | Throws `Error` |
| any | any duplicate `eventId` | ignored | unchanged | Returns input `ledger` reference unchanged |

---

## 5. Algorithms & Internal Helpers

### 5.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new Error('Principal cents must be greater than 0n')`.
2. Return a new `EscrowLedger`:
   - `principalCents`
   - `heldCents: principalCents`
   - `releasedCents: 0n`
   - `refundedCents: 0n`
   - `state: 'funded'`
   - `appliedEventIds: []`

### 5.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. **Non-empty Event ID Check**: If `event.eventId.length === 0`, throw `new Error('Event ID must be non-empty')`.
2. **Idempotency Check**: If `ledger.appliedEventIds.includes(event.eventId)`, return `ledger` immediately without modifying or validating state/amount (EARS Requirement 3).
3. **Action Dispatch**: Look up `ACTION_HANDLERS[event.action]` and invoke `handler(ledger, event)`.

### 5.3 Internal Helpers & Lookup Table

- **`applyStateToggle(ledger: EscrowLedger, event: EscrowEvent, expectedState: EscrowState, nextState: EscrowState): EscrowLedger`**
  - Validates `ledger.state === expectedState`; otherwise throws `new Error(...)`.
  - Validates `event.amountCents === 0n`; otherwise throws `new Error(...)`.
  - Returns `{ ...ledger, state: nextState, appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

- **`applyDisbursement(ledger: EscrowLedger, event: EscrowEvent, targetField: 'releasedCents' | 'refundedCents'): EscrowLedger`**
  - Validates `ledger.state === 'funded'`; otherwise throws `new Error(...)`.
  - Validates `event.amountCents >= 1n && event.amountCents <= ledger.heldCents`; otherwise throws `new Error(...)`.
  - Computes `nextHeldCents = ledger.heldCents - event.amountCents`.
  - Computes `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`.
  - Returns a new `EscrowLedger` updating `heldCents`, `[targetField]: ledger[targetField] + event.amountCents`, `state: nextState`, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.

- **`ACTION_HANDLERS: Record<ActionKind, (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger>`**
  - `freeze`: `(ledger, event) => applyStateToggle(ledger, event, 'funded', 'frozen')`
  - `unfreeze`: `(ledger, event) => applyStateToggle(ledger, event, 'frozen', 'funded')`
  - `release`: `(ledger, event) => applyDisbursement(ledger, event, 'releasedCents')`
  - `refund`: `(ledger, event) => applyDisbursement(ledger, event, 'refundedCents')`

### 5.4 Conservation & Immutability Guarantees
- **Principal Conservation**: `openEscrow` establishes `heldCents + releasedCents + refundedCents === principalCents`. Every disbursement subtracts `amountCents` from `heldCents` and adds the exact same `amountCents` to either `releasedCents` or `refundedCents`. Freeze/unfreeze do not alter balances. Thus the invariant holds inductively for all valid sequences.
- **Non-Mutation**: Spread syntax creates a new `EscrowLedger` and a new `appliedEventIds` array on every state-changing event, leaving the caller's `ledger` reference untouched.

---

## 6. Error Handling Behavior

All invalid operations throw a standard `Error` with a descriptive message and leave the input `ledger` unmodified:

| Condition | Function | Error Behavior |
| --- | --- | --- |
| `principalCents <= 0n` | `openEscrow` | Throws `Error` (`Principal cents must be greater than 0n`) |
| `event.eventId === ''` | `applyEscrowEvent` | Throws `Error` (`Event ID must be non-empty`) |
| `'freeze'` when `state !== 'funded'` | `applyEscrowEvent` | Throws `Error` indicating `'freeze'` requires `'funded'` state |
| `'freeze'` when `amountCents !== 0n` | `applyEscrowEvent` | Throws `Error` indicating `'freeze'` requires `0n` amount |
| `'unfreeze'` when `state !== 'frozen'` | `applyEscrowEvent` | Throws `Error` indicating `'unfreeze'` requires `'frozen'` state |
| `'unfreeze'` when `amountCents !== 0n` | `applyEscrowEvent` | Throws `Error` indicating `'unfreeze'` requires `0n` amount |
| `'release'` / `'refund'` when `state !== 'funded'` | `applyEscrowEvent` | Throws `Error` indicating disbursement requires `'funded'` state |
| `'release'` / `'refund'` when `amountCents < 1n` or `amountCents > ledger.heldCents` | `applyEscrowEvent` | Throws `Error` indicating amount is out of bounds (`1n..heldCents`) |

---

## 7. Verification Strategy (`tests/escrow.test.ts`)

Use `node:test` (`describe`, `it`) and `node:assert/strict` to verify:
1. **Initialization**: Positive `principalCents` sets `heldCents === principalCents`, `0n` released/refunded, `state: 'funded'`, `appliedEventIds: []`; `0n` and negative `principalCents` throw `Error`.
2. **Partial & Full Disbursements**: Partial `'release'` / `'refund'` keep `state: 'funded'`; exact remaining `'heldCents'` transitions `state` to `'closed'`; `heldCents + releasedCents + refundedCents === principalCents` holds after every step.
3. **Freeze / Unfreeze Lifecycle**: `'freeze'` transitions `'funded'` -> `'frozen'` and blocks `'release'` / `'refund'`; `'unfreeze'` transitions `'frozen'` -> `'funded'` and re-enables disbursements; non-zero amounts or invalid source states throw `Error`.
4. **Bounds & Empty Event ID Validation**: Empty `eventId`, `amountCents <= 0n`, and `amountCents > heldCents` on `'release'` / `'refund'` throw `Error`.
5. **Closed State Rejection**: New `eventId`s on `'closed'` ledgers throw `Error` for all four `ActionKind` values.
6. **Idempotency & Immutability**: Replaying an already-applied `eventId` in `'funded'`, `'frozen'`, or `'closed'` returns the exact `ledger` unchanged even if payload fields differ; input `ledger` and `appliedEventIds` are never mutated.

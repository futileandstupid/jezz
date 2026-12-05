# design.md
# Design: Escrow Ledger (`src/escrow.ts`)

## 1. Overview & Architecture

The Escrow Ledger is implemented as a pure, stateless functional module in Node-native TypeScript (`erasableSyntaxOnly`) at `src/escrow.ts`, with unit tests using `node:test` and `node:assert/strict` at `tests/escrow.test.ts`.

### Design Principles
- **Erasable TypeScript Syntax (`erasableSyntaxOnly`)**: Uses `type` aliases and `interface` definitions only; avoids `enum`, `namespace`, and parameter properties so the file runs directly in Node's native TypeScript strip-types mode.
- **Strict Immutability**: All exported interfaces use `readonly` properties and `readonly string[]`. Neither `openEscrow` nor `applyEscrowEvent` mutates input objects or arrays.
- **Exact `bigint` Arithmetic**: All monetary values are represented in integer cents as `bigint` (`0n`, `1n`, etc.), eliminating floating-point rounding errors and preserving `heldCents + releasedCents + refundedCents === principalCents`.
- **Table-Driven Dispatch**: Action handling is driven by a `Record<ActionKind, ActionHandler>` lookup table rather than long conditional chains, keeping control flow flat and cohesive.

### Module Layout
- `src/escrow.ts`: Public types, state transition / action handlers, `openEscrow`, and `applyEscrowEvent`.
- `tests/escrow.test.ts`: `node:test` suite verifying all EARS requirements (`REQ-1.1` through `REQ-5.1`) and acceptance scenarios.

---

## 2. Public Types & Function Signatures (`src/escrow.ts`)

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

## 3. State Machine & Invariants

### 3.1 State Transitions

- `'funded'`:
  - `'freeze'` (`amountCents === 0n`) -> `'frozen'` (balances unchanged)
  - `'release'` (`1n <= amountCents <= heldCents`) -> `'funded'` if `heldCents - amountCents > 0n`, else `'closed'`
  - `'refund'` (`1n <= amountCents <= heldCents`) -> `'funded'` if `heldCents - amountCents > 0n`, else `'closed'`
- `'frozen'`:
  - `'unfreeze'` (`amountCents === 0n`) -> `'funded'` (balances unchanged)
- `'closed'`:
  - Terminal state for new actions; only idempotent replays of already-applied `eventId`s succeed (returning `ledger` unchanged).

### 3.2 Conservation & Immutability Invariants
1. **Conservation (`REQ-5.1`)**: For every returned `EscrowLedger`, `heldCents + releasedCents + refundedCents === principalCents`.
2. **Non-Negativity**: `heldCents >= 0n`, `releasedCents >= 0n`, `refundedCents >= 0n`, and `principalCents > 0n`.
3. **Idempotency (`REQ-2.1`)**: If `ledger.appliedEventIds.includes(event.eventId)`, `applyEscrowEvent` returns the exact `ledger` reference immediately without validating state or amount.
4. **Non-Mutation (`REQ-2.2`)**: New events produce a new `EscrowLedger` object with a new `appliedEventIds` array (`[...ledger.appliedEventIds, event.eventId]`).

---

## 4. Algorithms & Internal Structure

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new Error('Principal must be greater than 0n cents')` (`REQ-1.1`).
2. Return (`REQ-1.2`):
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

### 4.2 Action Handler Table & Shared Helpers

Define an internal handler type:
```ts
type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;
```

To avoid duplicating logic between `'release'` and `'refund'`, use a shared parameterized helper `applyDisbursement(ledger: EscrowLedger, event: EscrowEvent, target: 'releasedCents' | 'refundedCents'): EscrowLedger`:
1. If `ledger.state !== 'funded'`, throw a descriptive `Error` (`REQ-4.1`).
2. If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw a descriptive `Error` (`REQ-4.2`).
3. Compute `nextHeldCents = ledger.heldCents - event.amountCents`.
4. Compute `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'` (`REQ-4.5`).
5. Return a new `EscrowLedger` with `heldCents: nextHeldCents`, the target field (`releasedCents` or `refundedCents`) incremented by `event.amountCents`, `state: nextState`, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.

To avoid duplicating logic between `'freeze'` and `'unfreeze'`, use a shared parameterized helper `applyStateControl(ledger: EscrowLedger, event: EscrowEvent, expectedState: EscrowState, nextState: EscrowState): EscrowLedger`:
1. If `event.amountCents !== 0n`, throw a descriptive `Error` (`REQ-3.1`).
2. If `ledger.state !== expectedState`, throw a descriptive `Error` (`REQ-3.3`, `REQ-3.5`).
3. Return a new `EscrowLedger` spreading `ledger` with `state: nextState` and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]` (`REQ-3.2`, `REQ-3.4`).

Map actions via a lookup table:
```ts
const ACTION_HANDLERS: Record<ActionKind, ActionHandler> = {
  release: (ledger, event) => applyDisbursement(ledger, event, 'releasedCents'),
  refund: (ledger, event) => applyDisbursement(ledger, event, 'refundedCents'),
  freeze: (ledger, event) => applyStateControl(ledger, event, 'funded', 'frozen'),
  unfreeze: (ledger, event) => applyStateControl(ledger, event, 'frozen', 'funded'),
};
```

### 4.3 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. **Idempotency Check (`REQ-2.1`)**:
   If `ledger.appliedEventIds.includes(event.eventId)`, return `ledger` immediately.
2. **Dispatch**:
   Look up `const handler = ACTION_HANDLERS[event.action]`.
   Return `handler(ledger, event)`.

---

## 5. Error-Handling Behavior

All invalid operations throw a standard `Error` with a descriptive message and leave input objects untouched:

| Function / Action | Invalid Condition | Behavior |
|---|---|---|
| `openEscrow` | `principalCents <= 0n` | Throws `Error` (e.g., `Principal must be a positive bigint amount in cents`) |
| `applyEscrowEvent` (any) | `event.eventId` already in `ledger.appliedEventIds` | Returns `ledger` unchanged (no error, regardless of `state` or `event` payload) |
| `'freeze'` | `event.amountCents !== 0n` | Throws `Error` (control events require `0n` cents) |
| `'freeze'` | `ledger.state !== 'funded'` | Throws `Error` (cannot freeze from `'frozen'` or `'closed'`) |
| `'unfreeze'` | `event.amountCents !== 0n` | Throws `Error` (control events require `0n` cents) |
| `'unfreeze'` | `ledger.state !== 'frozen'` | Throws `Error` (cannot unfreeze from `'funded'` or `'closed'`) |
| `'release'` / `'refund'` | `ledger.state !== 'funded'` | Throws `Error` (disbursements require `'funded'` state) |
| `'release'` / `'refund'` | `event.amountCents < 1n` or `event.amountCents > ledger.heldCents` | Throws `Error` (amount out of bounds `[1n, heldCents]`) |

---

## 6. Verification Plan (`tests/escrow.test.ts`)

Use Node's built-in `node:test` (`describe`, `it`) and `node:assert/strict` to verify:
1. **Opening**: Valid positive `bigint` principal initializes balances, `'funded'` state, and empty `appliedEventIds`; `0n` and negative `bigint` principals throw `Error`.
2. **Partial & Full Disbursements**: Partial `'release'` and `'refund'` update `heldCents`, `releasedCents`, and `refundedCents` while keeping `'funded'`; reducing `heldCents` to `0n` transitions to `'closed'`.
3. **Freeze / Unfreeze Controls**: `'freeze'` with `0n` moves `'funded'` -> `'frozen'`, blocks `'release'` / `'refund'` / `'freeze'`; `'unfreeze'` with `0n` moves `'frozen'` -> `'funded'`; non-zero amounts on `'freeze'` / `'unfreeze'` throw `Error`; `'unfreeze'` on `'funded'` or `'closed'` throws `Error`.
4. **Bounds & Terminal State**: `'release'` / `'refund'` with `0n`, `-1n`, or `> heldCents` throw `Error`; `'release'` / `'refund'` / `'freeze'` / `'unfreeze'` on `'closed'` throw `Error` for new `eventId`s.
5. **Idempotency & Immutability**: Replaying an already-applied `eventId` in `'funded'`, `'frozen'`, or `'closed'` returns the original `ledger` unchanged even with conflicting action/amount; original `ledger` and `appliedEventIds` remain unmutated after applying new events.
6. **Conservation Invariant**: Assert `heldCents + releasedCents + refundedCents === principalCents` after every valid state transition.

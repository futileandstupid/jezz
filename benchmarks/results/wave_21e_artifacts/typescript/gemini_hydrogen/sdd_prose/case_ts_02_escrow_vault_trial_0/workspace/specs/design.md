# design.md
# Design: Escrow Ledger (`src/escrow.ts`)

## 1. Overview & Architectural Principles

`src/escrow.ts` implements an immutable, idempotent, exact-integer escrow ledger as a pure functional state machine.

- **Runtime & TypeScript Constraints**: Targets Node-native TypeScript with `erasableSyntaxOnly` enabled (no `enum` declarations, no `namespace`, no constructor parameter properties). All exported and internal functions use explicit parameter and return type annotations, `readonly` interfaces/arrays, and zero `any` types.
- **Exact Integer Arithmetic**: All monetary values use `bigint` cents (`0n`, `1n`, etc.). Floating-point `number` values are never used, ensuring `principalCents === heldCents + releasedCents + refundedCents` holds exactly across every transition.
- **Immutability**: `openEscrow` and `applyEscrowEvent` are pure functions. Input `EscrowLedger` objects and `appliedEventIds` arrays are never mutated; state transitions return new `EscrowLedger` objects with a new `appliedEventIds` array (`[...ledger.appliedEventIds, event.eventId]`).
- **Idempotency-First Dispatch**: Duplicate `eventId` detection runs before state or amount validation so at-least-once retries always return `ledger` unchanged without throwing.
- **Table-Driven Action Dispatch**: `applyEscrowEvent` uses a `Record<ActionKind, ActionHandler>` lookup table rather than a long `if/else` chain, keeping each transition handler small and single-purpose.

---

## 2. Module Layout

| File | Responsibility |
| --- | --- |
| `src/escrow.ts` | Public types, `openEscrow`, `applyEscrowEvent`, and internal transition helpers |
| `tests/escrow.test.ts` | `node:test` + `node:assert/strict` unit test suite covering REQ-01 through REQ-13 |

---

## 3. Public Type & Function Definitions (`src/escrow.ts`)

All public symbols preserve the exact names, fields, and signatures from `spec.md`:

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

### Internal Types

```ts
type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;
```

---

## 4. State Machine & Transition Architecture

### States
- `'funded'`: Active escrow with `heldCents > 0n`. Accepts `release`, `refund`, and `freeze`.
- `'frozen'`: On-hold escrow with `heldCents > 0n`. Accepts only `unfreeze`.
- `'closed'`: Terminal escrow with `heldCents === 0n`. Accepts no new events (only idempotent replays of already-applied `eventId`s).

### State Transition Diagram

```text
openEscrow(principalCents > 0n)
        │
        ▼
   [ funded ] ──(freeze, 0n)──▶ [ frozen ]
     │   ▲                          │
     │   └─────(unfreeze, 0n)───────┘
     │
     ├──(release / refund, 1n <= amount < heldCents)──▶ [ funded ]
     │
     └──(release / refund, amount === heldCents)──────▶ [ closed ]
```

### Lookup Table Dispatch

A `const` lookup table maps each `ActionKind` to its dedicated handler:

```ts
const ACTION_HANDLERS: Record<ActionKind, ActionHandler> = {
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
  release: handleRelease,
  refund: handleRefund,
};
```

---

## 5. Algorithms

### 5.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new Error(...)` (REQ-01).
2. Return a new `EscrowLedger` (REQ-02):
   - `principalCents`
   - `heldCents: principalCents`
   - `releasedCents: 0n`
   - `refundedCents: 0n`
   - `state: 'funded'`
   - `appliedEventIds: []`

### 5.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. **Idempotency Check (REQ-03)**:
   - Check `if (ledger.appliedEventIds.includes(event.eventId))`.
   - If `true`, return `ledger` immediately (exact reference, unchanged balances, state, and `appliedEventIds`), regardless of `ledger.state`, `event.action`, or `event.amountCents`.
2. **Action Lookup**:
   - Look up `const handler = ACTION_HANDLERS[event.action]`.
   - Invoke and return `handler(ledger, event)`.

### 5.3 Freeze & Unfreeze Helpers (`handleFreeze`, `handleUnfreeze`)
To avoid duplicating state-transition and zero-amount validation logic, a shared helper `transitionHoldState` can parameterize `(ledger, event, expectedState, targetState)`:
1. If `event.amountCents !== 0n`, throw `new Error(...)` (REQ-04).
2. If `ledger.state !== expectedState`, throw `new Error(...)` (REQ-06 for `'freeze'` expecting `'funded'`; REQ-08 for `'unfreeze'` expecting `'frozen'`).
3. Return `{ ...ledger, state: targetState, appliedEventIds: [...ledger.appliedEventIds, event.eventId] }` (REQ-05, REQ-07, REQ-13).

- `handleFreeze(ledger, event)` calls `transitionHoldState(ledger, event, 'funded', 'frozen')`.
- `handleUnfreeze(ledger, event)` calls `transitionHoldState(ledger, event, 'frozen', 'funded')`.

### 5.4 Release & Refund Helpers (`handleRelease`, `handleRefund`)
A shared helper `validateDisbursement(ledger: EscrowLedger, event: EscrowEvent): bigint` enforces common preconditions:
1. If `ledger.state !== 'funded'`, throw `new Error(...)` (REQ-09).
2. If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw `new Error(...)` (REQ-10).
3. Compute `const nextHeldCents = ledger.heldCents - event.amountCents;` and return `nextHeldCents`.

Then:
- **`handleRelease(ledger, event)` (REQ-11, REQ-13)**:
  - `const nextHeldCents = validateDisbursement(ledger, event);`
  - Return:
    ```ts
    {
      principalCents: ledger.principalCents,
      heldCents: nextHeldCents,
      releasedCents: ledger.releasedCents + event.amountCents,
      refundedCents: ledger.refundedCents,
      state: nextHeldCents === 0n ? 'closed' : 'funded',
      appliedEventIds: [...ledger.appliedEventIds, event.eventId],
    }
    ```
- **`handleRefund(ledger, event)` (REQ-12, REQ-13)**:
  - `const nextHeldCents = validateDisbursement(ledger, event);`
  - Return:
    ```ts
    {
      principalCents: ledger.principalCents,
      heldCents: nextHeldCents,
      releasedCents: ledger.releasedCents,
      refundedCents: ledger.refundedCents + event.amountCents,
      state: nextHeldCents === 0n ? 'closed' : 'funded',
      appliedEventIds: [...ledger.appliedEventIds, event.eventId],
    }
    ```

### 5.5 Principal Conservation Proof
- **Base case (`openEscrow`)**: `heldCents + releasedCents + refundedCents = principalCents + 0n + 0n = principalCents`.
- **Inductive step (`freeze` / `unfreeze`)**: Cent balances are copied unchanged.
- **Inductive step (`release`)**: `(heldCents - amount) + (releasedCents + amount) + refundedCents = heldCents + releasedCents + refundedCents = principalCents`.
- **Inductive step (`refund`)**: `(heldCents - amount) + releasedCents + (refundedCents + amount) = heldCents + releasedCents + refundedCents = principalCents`.

---

## 6. Error-Handling Behavior

All invalid operations throw a standard `Error` with a descriptive message containing context (e.g., current state, action, or offending amount). No errors are silently swallowed.

| Condition | Function | Requirement | Behavior |
| --- | --- | --- | --- |
| `principalCents <= 0n` (`0n`, negative) | `openEscrow` | REQ-01 | Throw `Error('Principal must be greater than 0n')` |
| `event.eventId` already in `ledger.appliedEventIds` | `applyEscrowEvent` | REQ-03 | Return `ledger` unchanged (never throws) |
| `freeze` or `unfreeze` with `amountCents !== 0n` | `applyEscrowEvent` | REQ-04 | Throw `Error` specifying `amountCents` must be `0n` |
| `freeze` when `state !== 'funded'` | `applyEscrowEvent` | REQ-06 | Throw `Error` specifying invalid state for `freeze` |
| `unfreeze` when `state !== 'frozen'` | `applyEscrowEvent` | REQ-08 | Throw `Error` specifying invalid state for `unfreeze` |
| `release` or `refund` when `state !== 'funded'` | `applyEscrowEvent` | REQ-09 | Throw `Error` specifying invalid state for disbursement |
| `release` or `refund` with `amountCents < 1n` or `amountCents > heldCents` | `applyEscrowEvent` | REQ-10 | Throw `Error` specifying out-of-bounds `amountCents` |

---

## 7. Verification & Test Plan (`tests/escrow.test.ts`)

Use Node's built-in `node:test` (`describe`, `it`) and `node:assert/strict` (`assert.deepEqual`, `assert.equal`, `assert.throws`) with zero external dependencies:

1. **Opening**:
   - Valid positive `principalCents` (`10000n`, `1n`) initializes balances, `'funded'` state, and empty `appliedEventIds`.
   - `0n` and negative `principalCents` (`-500n`) throw `Error`.
2. **Disbursement & Closure**:
   - Partial `release` keeps `'funded'` state and updates `heldCents` and `releasedCents`.
   - Partial `refund` keeps `'funded'` state and updates `heldCents` and `refundedCents`.
   - Final `release` or `refund` reducing `heldCents` to `0n` transitions `state` to `'closed'`.
   - `heldCents + releasedCents + refundedCents === principalCents` asserted after every step.
3. **Freeze & Unfreeze**:
   - `freeze` with `0n` transitions `'funded'` -> `'frozen'` with unchanged balances.
   - `unfreeze` with `0n` transitions `'frozen'` -> `'funded'` with unchanged balances.
   - Non-zero `amountCents` (`1n`, `-1n`) throws on both `freeze` and `unfreeze`.
   - `freeze` from `'frozen'` or `'closed'` throws; `unfreeze` from `'funded'` or `'closed'` throws.
4. **Invalid Disbursements**:
   - `release` or `refund` in `'frozen'` or `'closed'` state throws.
   - `release` or `refund` in `'funded'` state with `0n`, `-10n`, or `heldCents + 1n` throws.
5. **Idempotency & Immutability**:
   - Replaying an `eventId` in `'funded'`, `'frozen'`, and `'closed'` states returns the exact `ledger` unchanged even with mismatched `action` or out-of-bounds `amountCents`.
   - Verify prior `EscrowLedger` snapshots and their `appliedEventIds` arrays are never mutated by subsequent `applyEscrowEvent` calls.

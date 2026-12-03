# Design Document: Deterministic Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Overview

The deterministic escrow ledger is implemented as a single cohesive, pure functional TypeScript module targeting Node-native TypeScript (`erasableSyntaxOnly`), with zero external runtime dependencies and a `node:test` verification suite.

### File Layout

| File | Responsibility |
|---|---|
| `src/escrow.ts` | Public domain types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`), ledger constructor (`openEscrow`), pure state-transition reducer (`applyEscrowEvent`), and internal validation/dispatch helpers. |
| `tests/escrow.test.ts` | Comprehensive `node:test` + `node:assert/strict` unit test suite verifying all EARS requirements (`REQ-01`-`REQ-18`), invariants, immutability, idempotency, and edge cases. |

### Architectural Principles

1. **Node-Native TypeScript (`erasableSyntaxOnly`)**: Uses only erasable type-level constructs (`type`, `interface`, `readonly`, `import type`). Avoids `enum`, `namespace`, and class parameter properties. No `any` types anywhere; all function parameters and return types are explicitly annotated.
2. **Pure Functional Immutability**: Neither `openEscrow` nor `applyEscrowEvent` mutates inputs. Every applied event produces a fresh `EscrowLedger` object and a fresh `appliedEventIds` array (`[...ledger.appliedEventIds, event.eventId]`). Idempotent replays return the original `ledger` reference unchanged.
3. **Exact `bigint` Monetary Arithmetic**: All monetary quantities (`principalCents`, `heldCents`, `releasedCents`, `refundedCents`, `amountCents`) are strictly `bigint` integers. No floating-point (`number`) conversions or operations are performed.
4. **Table-Driven Action Dispatch**: Instead of a long `if / else if` chain, `applyEscrowEvent` dispatches to cohesive per-action handler functions via a `Readonly<Record<ActionKind, ActionHandler>>` lookup table, ensuring compile-time exhaustiveness over `ActionKind`.

---

## 2. Public Contracts (`src/escrow.ts`)

All exported types and function signatures match `spec.md` verbatim:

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

## 3. Internal Structure & Helper Design

To keep control flow flat, cohesive, and free of duplicated validation logic, `src/escrow.ts` defines the following private (non-exported) types and helpers:

```ts
type ActionHandler = (
  ledger: EscrowLedger,
  event: EscrowEvent,
  nextEventIds: readonly string[],
) => EscrowLedger;
```

### Validation Helpers

| Helper | Signature | Responsibility |
|---|---|---|
| `assertExpectedState` | `(ledger: EscrowLedger, expected: EscrowState, action: ActionKind): void` | Throws a descriptive `Error` if `ledger.state !== expected`. |
| `assertZeroAmount` | `(amountCents: bigint, action: ActionKind): void` | Throws a descriptive `Error` if `amountCents !== 0n`. |
| `assertTransferAmount` | `(amountCents: bigint, heldCents: bigint, action: ActionKind): void` | Throws a descriptive `Error` if `amountCents < 1n` or `amountCents > heldCents`. |

### Action Handler Lookup Table

```ts
const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};
```

Each handler has a single focused responsibility:

- `handleRelease(ledger, event, nextEventIds)`: Validates `state === 'funded'` and `1n <= amountCents <= heldCents`, decrements `heldCents`, increments `releasedCents`, transitions `state` to `'closed'` iff `nextHeldCents === 0n` (otherwise `'funded'`), and attaches `nextEventIds`.
- `handleRefund(ledger, event, nextEventIds)`: Validates `state === 'funded'` and `1n <= amountCents <= heldCents`, decrements `heldCents`, increments `refundedCents`, transitions `state` to `'closed'` iff `nextHeldCents === 0n` (otherwise `'funded'`), and attaches `nextEventIds`.
- `handleFreeze(ledger, event, nextEventIds)`: Validates `state === 'funded'` and `amountCents === 0n`, transitions `state` to `'frozen'` with unchanged balances, and attaches `nextEventIds`.
- `handleUnfreeze(ledger, event, nextEventIds)`: Validates `state === 'frozen'` and `amountCents === 0n`, transitions `state` to `'funded'` with unchanged balances, and attaches `nextEventIds`.

---

## 4. Algorithms & Control Flow

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`

1. **Validate Principal (`REQ-02`)**:
   - If `principalCents <= 0n`, throw `new Error('Principal must be greater than 0n, received ' + principalCents.toString() + 'n')`.
2. **Construct Initial Ledger (`REQ-01`)**:
   - Return:
     ```ts
     {
       principalCents,
       heldCents: principalCents,
       releasedCents: 0n,
       refundedCents: 0n,
       state: 'funded',
       appliedEventIds: [],
     }
     ```

**Complexity**: O(1) time and space.

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`

1. **Idempotent Replay Check (`REQ-03`)**:
   - Check `ledger.appliedEventIds.includes(event.eventId)`.
   - If `true`, immediately return `ledger` unchanged without throwing, regardless of whether `ledger.state` is `'funded'`, `'frozen'`, or `'closed'`.
   - Performing this check first guarantees that replaying an already-applied `eventId` is always a no-op even after the ledger transitions to `'frozen'` or `'closed'`.
2. **Event ID Validation (`REQ-04`)**:
   - If `event.eventId.length === 0`, throw `new Error('Event ID must be a non-empty string')`.
3. **Handler Lookup**:
   - Guard against invalid runtime keys with `if (!Object.prototype.hasOwnProperty.call(ACTION_HANDLERS, event.action))`, throwing `new Error('Unsupported escrow action: ' + String(event.action))`.
   - Retrieve `const handler = ACTION_HANDLERS[event.action]`.
4. **Immutable Event Log Preparation (`REQ-05`)**:
   - Construct `const nextEventIds: readonly string[] = [...ledger.appliedEventIds, event.eventId]`.
5. **Execute Action Handler (`REQ-06`-`REQ-14`)**:
   - Invoke `return handler(ledger, event, nextEventIds)`.
   - **`handleFreeze`**:
     1. `assertExpectedState(ledger, 'funded', 'freeze')`
     2. `assertZeroAmount(event.amountCents, 'freeze')`
     3. Return `{ ...ledger, state: 'frozen', appliedEventIds: nextEventIds }`.
   - **`handleUnfreeze`**:
     1. `assertExpectedState(ledger, 'frozen', 'unfreeze')`
     2. `assertZeroAmount(event.amountCents, 'unfreeze')`
     3. Return `{ ...ledger, state: 'funded', appliedEventIds: nextEventIds }`.
   - **`handleRelease`**:
     1. `assertExpectedState(ledger, 'funded', 'release')`
     2. `assertTransferAmount(event.amountCents, ledger.heldCents, 'release')`
     3. `const heldCents = ledger.heldCents - event.amountCents;`
     4. `const releasedCents = ledger.releasedCents + event.amountCents;`
     5. `const state: EscrowState = heldCents === 0n ? 'closed' : 'funded';`
     6. Return `{ principalCents: ledger.principalCents, heldCents, releasedCents, refundedCents: ledger.refundedCents, state, appliedEventIds: nextEventIds }`.
   - **`handleRefund`**:
     1. `assertExpectedState(ledger, 'funded', 'refund')`
     2. `assertTransferAmount(event.amountCents, ledger.heldCents, 'refund')`
     3. `const heldCents = ledger.heldCents - event.amountCents;`
     4. `const refundedCents = ledger.refundedCents + event.amountCents;`
     5. `const state: EscrowState = heldCents === 0n ? 'closed' : 'funded';`
     6. Return `{ principalCents: ledger.principalCents, heldCents, releasedCents: ledger.releasedCents, refundedCents, state, appliedEventIds: nextEventIds }`.

**Complexity**: O(N) time and space where `N = ledger.appliedEventIds.length` (linear scan for idempotency check and shallow copy of `appliedEventIds` to preserve immutability).

---

## 5. Invariant Analysis

### Principal Conservation (`REQ-15`)

For every ledger `L` returned by `openEscrow` or `applyEscrowEvent`:
- `L.principalCents > 0n`
- `L.heldCents >= 0n`, `L.releasedCents >= 0n`, `L.refundedCents >= 0n`
- `L.heldCents + L.releasedCents + L.refundedCents === L.principalCents`

**Inductive proof**:
- **Base case (`openEscrow`)**: `principalCents > 0n` is enforced; `heldCents = principalCents`, `releasedCents = 0n`, `refundedCents = 0n`, so the sum equals `principalCents` and all components are non-negative.
- **Inductive step (`applyEscrowEvent`)**:
  - Idempotent replay: returns `ledger` unchanged, preserving the invariant.
  - `freeze` / `unfreeze`: balances are unchanged, preserving the invariant.
  - `release` with `1n <= amountCents <= ledger.heldCents`: `heldCents' = heldCents - amountCents >= 0n`, `releasedCents' = releasedCents + amountCents >= 0n`, `refundedCents' = refundedCents`. Sum: `(held - a) + (released + a) + refunded === principalCents`.
  - `refund` with `1n <= amountCents <= ledger.heldCents`: `heldCents' = heldCents - amountCents >= 0n`, `refundedCents' = refundedCents + amountCents >= 0n`, `releasedCents' = releasedCents`. Sum: `(held - a) + released + (refunded + a) === principalCents`.

### Closed State Biconditional (`REQ-16`)

For every ledger `L`, `(L.state === 'closed') === (L.heldCents === 0n)`:
- **Base case (`openEscrow`)**: `heldCents = principalCents > 0n` and `state = 'funded'`, so both sides are `false`.
- **`freeze` / `unfreeze`**: Valid only when `state` is `'funded'` or `'frozen'`, so by induction `heldCents > 0n`. Resulting `state` is `'frozen'` or `'funded'` with unchanged `heldCents > 0n`.
- **`release` / `refund`**: Explicitly computes `state = heldCents === 0n ? 'closed' : 'funded'`, satisfying the biconditional by construction.

---

## 6. Error-Handling Behavior

All invalid inputs and disallowed transitions throw standard `Error` instances with clear, diagnostic messages and never mutate the input ledger or silently swallow failures.

| Condition | Requirement | Error Trigger & Message Pattern |
|---|---|---|
| `openEscrow(principalCents <= 0n)` | `REQ-02` | `Principal must be greater than 0n, received <value>n` |
| `applyEscrowEvent` with `event.eventId === ''` (not already applied) | `REQ-04` | `Event ID must be a non-empty string` |
| `freeze` when `ledger.state !== 'funded'` | `REQ-08` | `Cannot apply 'freeze' in state '<state>'; expected 'funded'` |
| `unfreeze` when `ledger.state !== 'frozen'` | `REQ-10` | `Cannot apply 'unfreeze' in state '<state>'; expected 'frozen'` |
| `freeze` or `unfreeze` with `amountCents !== 0n` | `REQ-06` | `Action '<action>' requires amountCents to be 0n, received <value>n` |
| `release` or `refund` when `ledger.state !== 'funded'` | `REQ-11` | `Cannot apply '<action>' in state '<state>'; expected 'funded'` |
| `release` or `refund` with `amountCents < 1n` | `REQ-12` | `Action '<action>' requires amountCents >= 1n, received <value>n` |
| `release` or `refund` with `amountCents > ledger.heldCents` | `REQ-12` | `Action '<action>' amount <amount>n exceeds held balance <held>n` |
| Runtime unknown `event.action` | Defensive | `Unsupported escrow action: <action>` |

---

## 7. Verification Strategy (`tests/escrow.test.ts`)

The test suite will use `node:test` (`describe`, `it`) and `node:assert/strict` (`assert`), organized into focused test groups:

1. **`openEscrow` creation & validation (`REQ-01`, `REQ-02`)**:
   - Opens ledger with positive `bigint` (including values exceeding `Number.MAX_SAFE_INTEGER`, e.g., `9_007_199_254_740_993n`).
   - Rejects `0n` and negative amounts (`-1n`, `-500n`).
2. **`release` and `refund` transitions (`REQ-11`-`REQ-16`)**:
   - Partial `release` keeps `state: 'funded'` and updates balances.
   - Partial `refund` followed by remaining `release` closes the ledger (`state: 'closed'`, `heldCents: 0n`).
   - Full `refund` closes the ledger immediately.
   - Rejects `amountCents` of `0n`, `-1n`, and `heldCents + 1n`.
   - Rejects `release` and `refund` in `'frozen'` and `'closed'` states.
3. **`freeze` and `unfreeze` transitions (`REQ-06`-`REQ-10`)**:
   - `freeze` from `'funded'` to `'frozen'` with `0n`, then `unfreeze` from `'frozen'` to `'funded'` with `0n`.
   - Rejects non-zero amounts (`1n`, `-1n`) for both `freeze` and `unfreeze`.
   - Rejects `freeze` when `'frozen'` or `'closed'`; rejects `unfreeze` when `'funded'` or `'closed'`.
4. **Idempotency & Immutability (`REQ-03`, `REQ-04`, `REQ-05`)**:
   - Replaying an already-applied `eventId` returns the exact `ledger` reference unchanged in `'funded'`, `'frozen'`, and `'closed'` states without throwing.
   - Rejects empty `eventId` (`''`).
   - Verifies prior `EscrowLedger` objects and their `appliedEventIds` arrays are never mutated after subsequent events.
5. **Invariant Assertions (`REQ-15`, `REQ-16`, `REQ-17`)**:
   - Shared helper `assertLedgerInvariants(ledger)` executed after every valid transition verifying `heldCents + releasedCents + refundedCents === principalCents`, non-negativity, and `(state === 'closed') === (heldCents === 0n)`.

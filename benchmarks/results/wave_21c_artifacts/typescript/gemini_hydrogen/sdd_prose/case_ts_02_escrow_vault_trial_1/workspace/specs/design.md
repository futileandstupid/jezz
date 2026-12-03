# Design Document: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Layout

The escrow ledger is implemented as a pure, stateless functional module in Node-native TypeScript (`erasableSyntaxOnly`), with zero external runtime dependencies and zero floating-point arithmetic.

- **Implementation Module**: `src/escrow.ts`
- **Verification Suite**: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`)

### TypeScript & Runtime Constraints
- Compatible with Node-native TypeScript stripping (`erasableSyntaxOnly`): union string literal types instead of `enum`, no `namespace`, no parameter properties, and no `any`.
- All monetary values use `bigint` representing exact integer cents (`0n`, `1n`, etc.).
- All exported interfaces and arrays are `readonly` (`readonly string[]`), and all operations return new `EscrowLedger` values without mutating inputs.

---

## 2. Public Types & Function Signatures

The following public API in `src/escrow.ts` preserves the exact names, fields, and signatures from `spec.md`:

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

## 3. State Machine & Conservation Invariant

### 3.1 State Transitions

| Current State | Action | Preconditions | Next State | Balance Effect | Event Recorded |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Any (`funded`, `frozen`, `closed`) | Any | `event.eventId` in `ledger.appliedEventIds` | Unchanged | Unchanged (returns `ledger` reference) | No (already present) |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` | Unchanged | Yes |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` | Unchanged | Yes |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amountCents`, `releasedCents += amountCents` | Yes |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amountCents`, `refundedCents += amountCents` | Yes |
| `'frozen'` / `'closed'` | `'release'` / `'refund'` | New `eventId` | *Throws `Error`* | — | — |
| `'frozen'` / `'closed'` | `'freeze'` | New `eventId` | *Throws `Error`* | — | — |
| `'funded'` / `'closed'` | `'unfreeze'` | New `eventId` | *Throws `Error`* | — | — |

### 3.2 Conservation Invariant
Across `openEscrow` and every valid `applyEscrowEvent` transition:

```text
heldCents + releasedCents + refundedCents === principalCents
```

Because `release` and `refund` subtract `amountCents` from `heldCents` and add the exact same `bigint` `amountCents` to `releasedCents` or `refundedCents`, and `freeze`/`unfreeze` leave all cent fields untouched, the sum is strictly conserved by construction.

---

## 4. Algorithms & Internal Design

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new Error('Principal must be greater than 0n')` (with the actual value in the message).
2. Return a new `EscrowLedger`:
   - `principalCents`
   - `heldCents: principalCents`
   - `releasedCents: 0n`
   - `refundedCents: 0n`
   - `state: 'funded'`
   - `appliedEventIds: []`

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. **Idempotency Check (First)**:
   - Check `if (ledger.appliedEventIds.includes(event.eventId))`.
   - If true, immediately return `ledger` unchanged. Running this check before state or amount validation guarantees REQ-2.1: duplicate `eventId` deliveries are idempotent in `'funded'`, `'frozen'`, and `'closed'` states and never throw on replay.
2. **Action Dispatch via Lookup Table**:
   - Define an internal handler type:
     ```ts
     type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;
     ```
   - Map each `ActionKind` in a `Record<ActionKind, ActionHandler>` lookup table (`ACTION_HANDLERS`):
     - `freeze`: `applyFreeze`
     - `unfreeze`: `applyUnfreeze`
     - `release`: `(l, e) => applySettlement(l, e, 'release')`
     - `refund`: `(l, e) => applySettlement(l, e, 'refund')`
   - Look up `ACTION_HANDLERS[event.action]` and invoke it.

### 4.3 Internal Helpers

#### `applyStateToggle` / `applyFreeze` & `applyUnfreeze`
To avoid duplicating freeze/unfreeze validation logic, use a shared helper `applyStateTransition(ledger, event, expectedState, nextState)`:
1. Validate `event.amountCents === 0n`; otherwise throw `new Error(...)`.
2. Validate `ledger.state === expectedState`; otherwise throw `new Error(...)`.
3. Return `{ ...ledger, state: nextState, appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

- `applyFreeze` calls `applyStateTransition(ledger, event, 'funded', 'frozen')`.
- `applyUnfreeze` calls `applyStateTransition(ledger, event, 'frozen', 'funded')`.

#### `applySettlement(ledger: EscrowLedger, event: EscrowEvent, kind: 'release' | 'refund'): EscrowLedger`
1. Validate `ledger.state === 'funded'`; otherwise throw `new Error(...)`.
2. Validate `event.amountCents >= 1n && event.amountCents <= ledger.heldCents`; otherwise throw `new Error(...)`.
3. Compute `nextHeldCents = ledger.heldCents - event.amountCents`.
4. Compute `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`.
5. Compute updated settlement totals:
   - `releasedCents`: `kind === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents`
   - `refundedCents`: `kind === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents`
6. Return `{ ...ledger, heldCents: nextHeldCents, releasedCents, refundedCents, state: nextState, appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

### 4.4 Immutability Guarantees
- Input `ledger` is never mutated; spread syntax creates a shallow new `EscrowLedger` object.
- `ledger.appliedEventIds` is never mutated (`push` is never called on it); a new array `[...ledger.appliedEventIds, event.eventId]` is created on every applied event.

---

## 5. Error-Handling Behavior

All validation failures throw standard `Error` instances with descriptive messages including the offending action, state, or amount:

| Condition | Error Thrown |
| :--- | :--- |
| `openEscrow(principalCents)` with `principalCents <= 0n` | `Error`: principal cents must be strictly positive (`> 0n`) |
| `freeze` with `amountCents !== 0n` | `Error`: `freeze` requires `amountCents === 0n` |
| `unfreeze` with `amountCents !== 0n` | `Error`: `unfreeze` requires `amountCents === 0n` |
| `freeze` when `ledger.state !== 'funded'` | `Error`: cannot `freeze` ledger in non-`funded` state |
| `unfreeze` when `ledger.state !== 'frozen'` | `Error`: cannot `unfreeze` ledger in non-`frozen` state |
| `release` or `refund` when `ledger.state !== 'funded'` | `Error`: cannot settle (`release`/`refund`) ledger in non-`funded` state |
| `release` or `refund` with `amountCents < 1n` | `Error`: settlement `amountCents` must be at least `1n` |
| `release` or `refund` with `amountCents > ledger.heldCents` | `Error`: settlement `amountCents` exceeds `heldCents` |

---

## 6. Verification Plan (`tests/escrow.test.ts`)

Using `node:test` (`describe`, `it`) and `node:assert/strict`, verify:
1. **Initialization (REQ-1)**: valid positive `bigint` principal initializes expected fields; `0n` and negative `bigint` values throw `Error`.
2. **Idempotent Replay (REQ-2)**: replaying an already-applied `eventId` in `'funded'`, `'frozen'`, and `'closed'` states returns the exact `ledger` unchanged without throwing.
3. **Freeze/Unfreeze (REQ-3)**: `'funded' -> 'frozen' -> 'funded'` with `0n` preserves balances and appends `eventId`s; non-zero `amountCents` throws; `freeze` from `'frozen'`/`'closed'` throws; `unfreeze` from `'funded'`/`'closed'` throws.
4. **Release/Refund & Auto-Close (REQ-4)**: partial `release` and `refund` update balances and keep `'funded'`; final settlement reducing `heldCents` to `0n` transitions `state` to `'closed'`; settlements in `'frozen'`/`'closed'` throw; settlements with `0n`, negative, or `> heldCents` throw.
5. **Conservation & Immutability (REQ-5)**: `heldCents + releasedCents + refundedCents === principalCents` holds after every step; original `ledger` and `ledger.appliedEventIds` remain unmodified after transitions.

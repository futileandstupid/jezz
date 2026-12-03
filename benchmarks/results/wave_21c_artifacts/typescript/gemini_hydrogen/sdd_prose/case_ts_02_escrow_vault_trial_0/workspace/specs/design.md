# design.md
# Design: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Constraints

- **Target Implementation**: `src/escrow.ts`
- **Test Suite**: `tests/escrow.test.ts` (using Node's built-in `node:test` and `node:assert/strict`)
- **Language Target**: Node-native TypeScript compatible with `erasableSyntaxOnly` (no runtime `enum`s, no parameter properties, no `any`). All types, interfaces, parameters, and return types are explicitly annotated with `readonly` fields.
- **Arithmetic**: All monetary values use exact `bigint` integer cents. Floating-point arithmetic is strictly forbidden.
- **Immutability**: `EscrowLedger` and its `appliedEventIds` array are never mutated in place; every state-changing call returns a newly allocated `EscrowLedger` and a new `appliedEventIds` array.

## 2. Public API & Type Definitions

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

## 3. State Machine & Transition Rules

| Current `state` | `action` | Preconditions (non-duplicate `eventId`) | Next `state` |
| --- | --- | --- | --- |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` |
| Any | Any | `event.eventId` already in `ledger.appliedEventIds` | Unchanged (returns `ledger` as-is) |

All other `(state, action, amountCents)` combinations for non-duplicate `eventId`s throw a descriptive `Error`.

## 4. Algorithms & Internal Design

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new Error('principalCents must be strictly positive (> 0n)')`.
2. Return a new `EscrowLedger`:
   - `principalCents`
   - `heldCents: principalCents`
   - `releasedCents: 0n`
   - `refundedCents: 0n`
   - `state: 'funded'`
   - `appliedEventIds: []`

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. **Idempotency Short-Circuit (REQ-2.1)**:
   - Check `ledger.appliedEventIds.includes(event.eventId)` before any state or amount validation.
   - If `true`, return `ledger` immediately without mutation and without throwing, regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`).
2. **Action Dispatch via Lookup Table**:
   - Use a `Record<ActionKind, (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger>` handler map (`ACTION_HANDLERS`) rather than a long conditional chain.
   - Look up `ACTION_HANDLERS[event.action]`. If missing at runtime, throw a descriptive `Error`.
3. **Freeze / Unfreeze Handler (`applyFreezeTransition`)**:
   - Parameterized helper handling `'freeze'` (requires `state === 'funded'`, transitions to `'frozen'`) and `'unfreeze'` (requires `state === 'frozen'`, transitions to `'funded'`).
   - Validate `event.amountCents === 0n`; otherwise throw `Error`.
   - Validate `ledger.state === expectedState`; otherwise throw `Error`.
   - Return `{ ...ledger, state: nextState, appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.
4. **Release / Refund Handler (`applySettlement`)**:
   - Parameterized helper handling `'release'` (adds to `releasedCents`) and `'refund'` (adds to `refundedCents`).
   - Validate `ledger.state === 'funded'`; otherwise throw `Error`.
   - Validate `event.amountCents >= 1n && event.amountCents <= ledger.heldCents`; otherwise throw `Error`.
   - Compute `nextHeld = ledger.heldCents - event.amountCents`.
   - Compute `nextState: EscrowState = nextHeld === 0n ? 'closed' : 'funded'`.
   - Return a new `EscrowLedger` updating `heldCents: nextHeld`, the target settlement bucket (`releasedCents` or `refundedCents`), `state: nextState`, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.

## 5. Error-Handling Behavior

All validation failures throw a standard `Error` with a descriptive message (no silent failures):

- `openEscrow` with `principalCents <= 0n`: throws `Error` indicating principal must be greater than `0n`.
- `freeze` / `unfreeze` with `amountCents !== 0n`: throws `Error` indicating freeze/unfreeze events require `0n` cents.
- `freeze` when `ledger.state !== 'funded'`: throws `Error` indicating escrow can only be frozen from `'funded'` state.
- `unfreeze` when `ledger.state !== 'frozen'`: throws `Error` indicating escrow can only be unfrozen from `'frozen'` state.
- `release` / `refund` when `ledger.state !== 'funded'`: throws `Error` indicating funds can only be released or refunded in `'funded'` state.
- `release` / `refund` when `amountCents < 1n` or `amountCents > ledger.heldCents`: throws `Error` indicating amount is out of valid range `[1n, heldCents]`.

## 6. Invariants & Verification Strategy

- **Principal Conservation Invariant**: For every returned `EscrowLedger`, `ledger.heldCents + ledger.releasedCents + ledger.refundedCents === ledger.principalCents` holds by construction (`openEscrow` sets `heldCents = principalCents` with `0n` released/refunded; `applySettlement` subtracts `event.amountCents` from `heldCents` and adds the exact same `bigint` to either `releasedCents` or `refundedCents`).
- **Test Plan (`tests/escrow.test.ts`)**:
  - Use `node:test` (`describe`, `it`) and `node:assert/strict`.
  - Verify `openEscrow` for valid positive `bigint` and rejection of `0n` and negative `bigint`.
  - Verify idempotency of duplicate `eventId` across `'funded'`, `'frozen'`, and `'closed'` states (even with differing action/amount).
  - Verify `freeze` and `unfreeze` transitions, rejection of non-zero amounts, and rejection in invalid states.
  - Verify partial and full `release` / `refund` flows, automatic transition to `'closed'` at `heldCents === 0n`, rejection in `'frozen'`/`'closed'` states, and rejection for `0n`, negative, or `> heldCents` amounts.
  - Verify immutability of input `ledger` and `ledger.appliedEventIds` and principal conservation after every operation.

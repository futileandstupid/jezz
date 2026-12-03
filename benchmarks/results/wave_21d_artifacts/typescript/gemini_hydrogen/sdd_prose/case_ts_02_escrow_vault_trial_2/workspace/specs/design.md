# design.md
# Design: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Layout

- **Implementation module**: `src/escrow.ts`
- **Unit test suite**: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`)
- **TypeScript target**: Node-native TypeScript compatible with `erasableSyntaxOnly` (no `enum`, no parameter properties, no namespaces; only type-only unions, interfaces, and functions).
- **Typing discipline**: Explicit parameter and return type annotations on all functions and helpers, `readonly` properties on all interfaces and array types, and zero `any` types.
- **Arithmetic & Immutability**: All monetary values use `bigint` cents for exact integer arithmetic. `EscrowLedger` and `appliedEventIds` are treated as strictly immutable inputs; state transitions return new object and array instances.

## 2. Public Types & Function Signatures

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
  event: EscrowEvent
): EscrowLedger;
```

## 3. State Machine & Transition Rules

```text
[openEscrow(principalCents > 0n)] --> funded

funded   -- freeze   (amountCents === 0n) ------------------> frozen
frozen   -- unfreeze (amountCents === 0n) ------------------> funded
funded   -- release  (1n <= amountCents < heldCents) -------> funded
funded   -- refund   (1n <= amountCents < heldCents) -------> funded
funded   -- release  (amountCents === heldCents) -----------> closed
funded   -- refund   (amountCents === heldCents) -----------> closed
```

- **Idempotency across all states**: If `event.eventId` is already in `ledger.appliedEventIds`, `applyEscrowEvent` immediately returns `ledger` unchanged without validating state or amount and without throwing.
- **Closed state**: Once `heldCents === 0n`, `state` transitions to `'closed'`. No non-duplicate events are valid in `'closed'`.

## 4. Internal Design & Algorithms

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`

1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new Error('Principal must be greater than 0n cents')`.
2. Return:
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

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`

1. **Idempotency Check**:
   - If `ledger.appliedEventIds.includes(event.eventId)`, return `ledger` (exact reference, no mutation, no error).
2. **Action Dispatch via Lookup Table**:
   - Define a `Record<ActionKind, ActionHandler>` mapping each `ActionKind` to its handler function, avoiding long `if/else if` chains:
     - `'freeze'` -> `applyFreezeTransition(ledger, event, 'funded', 'frozen')`
     - `'unfreeze'` -> `applyFreezeTransition(ledger, event, 'frozen', 'funded')`
     - `'release'` -> `applyDisbursement(ledger, event, 'release')`
     - `'refund'` -> `applyDisbursement(ledger, event, 'refund')`
   - If a runtime caller passes an unknown action, throw a descriptive `Error`.

### 4.3 Shared Helpers

1. **`applyFreezeTransition(ledger, event, expectedState, nextState)`**:
   - Verify `event.amountCents === 0n`; otherwise throw `new Error(...)`.
   - Verify `ledger.state === expectedState`; otherwise throw `new Error(...)`.
   - Return `{ ...ledger, state: nextState, appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

2. **`applyDisbursement(ledger, event, kind)`**:
   - Verify `ledger.state === 'funded'`; otherwise throw `new Error(...)`.
   - Verify `event.amountCents >= 1n && event.amountCents <= ledger.heldCents`; otherwise throw `new Error(...)`.
   - Compute `nextHeldCents = ledger.heldCents - event.amountCents`.
   - Compute `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`.
   - Compute updated `releasedCents` and `refundedCents` based on `kind`:
     - `'release'`: `releasedCents = ledger.releasedCents + event.amountCents`, `refundedCents = ledger.refundedCents`
     - `'refund'`: `releasedCents = ledger.releasedCents`, `refundedCents = ledger.refundedCents + event.amountCents`
   - Return:
     ```ts
     {
       principalCents: ledger.principalCents,
       heldCents: nextHeldCents,
       releasedCents,
       refundedCents,
       state: nextState,
       appliedEventIds: [...ledger.appliedEventIds, event.eventId],
     }
     ```

### 4.4 Conservation Invariant

- On `openEscrow`: `principalCents + 0n + 0n === principalCents`.
- On `freeze` / `unfreeze`: balances are copied unchanged, preserving `heldCents + releasedCents + refundedCents === principalCents`.
- On `release` / `refund`: `heldCents` decreases by `event.amountCents` while either `releasedCents` or `refundedCents` increases by `event.amountCents`, so the sum remains strictly equal to `principalCents`.

## 5. Error Handling Matrix

| Condition | Function | Error Behavior |
| --- | --- | --- |
| `principalCents <= 0n` | `openEscrow` | Throws `Error` describing positive principal requirement |
| Duplicate `event.eventId` | `applyEscrowEvent` | Does not throw; returns `ledger` unchanged in any state |
| `'freeze'` or `'unfreeze'` with `amountCents !== 0n` | `applyEscrowEvent` | Throws `Error` requiring `0n` amount |
| `'freeze'` when `state !== 'funded'` | `applyEscrowEvent` | Throws `Error` indicating invalid state for freeze |
| `'unfreeze'` when `state !== 'frozen'` | `applyEscrowEvent` | Throws `Error` indicating invalid state for unfreeze |
| `'release'` or `'refund'` when `state !== 'funded'` | `applyEscrowEvent` | Throws `Error` indicating ledger must be `'funded'` |
| `'release'` or `'refund'` with `amountCents < 1n` or `> heldCents` | `applyEscrowEvent` | Throws `Error` indicating out-of-range disbursement amount |

## 6. Verification Plan (`tests/escrow.test.ts`)

Unit tests using `node:test` (`describe`, `it`) and `node:assert/strict` will verify:
1. `openEscrow` initializes valid positive `bigint` principals and rejects `0n` and negative principals.
2. Partial and full `'release'` and `'refund'` transitions update balances accurately, transition to `'closed'` only when `heldCents === 0n`, and preserve `heldCents + releasedCents + refundedCents === principalCents`.
3. Duplicate `eventId` returns the exact input `ledger` unchanged across `'funded'`, `'frozen'`, and `'closed'` states, even if the duplicate event's payload would otherwise be invalid.
4. `'freeze'` and `'unfreeze'` succeed with `0n` in `'funded'` and `'frozen'` states respectively, and throw on non-zero amounts or invalid states.
5. `'release'` and `'refund'` throw in `'frozen'` and `'closed'` states, and throw when `amountCents` is `0n`, negative, or exceeds `heldCents`.
6. Input `ledger` and `appliedEventIds` remain unmutated after every `applyEscrowEvent` call.

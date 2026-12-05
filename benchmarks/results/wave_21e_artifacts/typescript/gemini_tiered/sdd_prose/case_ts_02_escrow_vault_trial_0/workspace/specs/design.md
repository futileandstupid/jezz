# Design Document: Immutable Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Layout

The escrow ledger is implemented as a pure, stateless functional module in Node-native TypeScript (`erasableSyntaxOnly`) with zero external runtime dependencies.

### File Layout
- `src/escrow.ts` — Public types, interfaces, action handler dispatch table, and pure state-transition functions (`openEscrow`, `applyEscrowEvent`).
- `tests/escrow.test.ts` — Unit and invariant verification suite authored with `node:test` and `node:assert/strict`.

### Language & Runtime Constraints
- **Node-native TypeScript (`erasableSyntaxOnly`)**: Uses union string literal types (`EscrowState`, `ActionKind`) and `readonly` interfaces only. Avoids `enum`, `namespace`, decorators, and constructor parameter properties.
- **Strict Type Safety**: All parameters, return types, internal helpers, and lookup tables are explicitly annotated without `any`.
- **Exact Integer Arithmetic**: All monetary balances and event amounts are `bigint` values representing integer cents. No `number` conversions or floating-point operations are performed.
- **Pure Immutability**: Every state transition returns a new `EscrowLedger` object and a new `appliedEventIds` array without mutating input references.

---

## 2. Exact Public API Definitions

All public exports in `src/escrow.ts` match `spec.md` verbatim:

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

---

## 3. State Machine & Control Flow

### State Transition Matrix

| Current State | Event Action | Amount Constraint | Next State | Balance Effect |
| :--- | :--- | :--- | :--- | :--- |
| Any (`funded`, `frozen`, `closed`) | Any (duplicate `eventId`) | Ignored (idempotent replay) | Unchanged | Unchanged (returns input `ledger`) |
| `funded` | `release` | `1n <= amountCents <= heldCents` | `closed` if `heldCents - amountCents === 0n`, else `funded` | `heldCents -= amountCents`, `releasedCents += amountCents` |
| `funded` | `refund` | `1n <= amountCents <= heldCents` | `closed` if `heldCents - amountCents === 0n`, else `funded` | `heldCents -= amountCents`, `refundedCents += amountCents` |
| `funded` | `freeze` | `amountCents === 0n` | `frozen` | Unchanged |
| `frozen` | `unfreeze` | `amountCents === 0n` | `funded` | Unchanged |
| Any other combination | — | — | Error thrown | No state change |

### Dispatch Architecture

To avoid long `if/else if` chains (Article VI), `applyEscrowEvent` delegates action-specific validation and transition logic through a typed lookup table:

```ts
type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};
```

A shared internal helper `validateDisbursement(ledger: EscrowLedger, event: EscrowEvent): void` encapsulates the common state and bounds checks for `release` and `refund` without duplicating validation logic.

---

## 4. Algorithms

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n` (REQ-002).
   - If `principalCents <= 0n`, throw `new Error(...)` describing that `principalCents` must be greater than `0n`.
2. Return a fresh `EscrowLedger` literal (REQ-001):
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

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. **Idempotency Short-Circuit (REQ-003)**:
   - Check `ledger.appliedEventIds.includes(event.eventId)` **before** any state or amount validation.
   - If `true`, immediately return `ledger` unchanged (preserving exact reference and contents across `'funded'`, `'frozen'`, and `'closed'` states).
2. **Action Lookup**:
   - Resolve `const handler: ActionHandler | undefined = ACTION_HANDLERS[event.action]`.
   - If `handler === undefined` (defensive guard for untyped runtime callers), throw `new Error(\`Unsupported escrow action: ${String(event.action)}\`)`.
3. **Execute Action Handler**:
   - **`handleRelease(ledger, event)`** (REQ-004, REQ-005, REQ-006):
     1. Call `validateDisbursement(ledger, event)`:
        - If `ledger.state !== 'funded'`, throw `Error`.
        - If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw `Error`.
     2. Compute `nextHeldCents = ledger.heldCents - event.amountCents`.
     3. Compute `nextReleasedCents = ledger.releasedCents + event.amountCents`.
     4. Compute `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`.
     5. Return `{ ...ledger, heldCents: nextHeldCents, releasedCents: nextReleasedCents, state: nextState, appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.
   - **`handleRefund(ledger, event)`** (REQ-004, REQ-005, REQ-007):
     1. Call `validateDisbursement(ledger, event)`.
     2. Compute `nextHeldCents = ledger.heldCents - event.amountCents`.
     3. Compute `nextRefundedCents = ledger.refundedCents + event.amountCents`.
     4. Compute `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`.
     5. Return `{ ...ledger, heldCents: nextHeldCents, refundedCents: nextRefundedCents, state: nextState, appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.
   - **`handleFreeze(ledger, event)`** (REQ-008, REQ-009, REQ-010):
     1. If `event.amountCents !== 0n`, throw `Error`.
     2. If `ledger.state !== 'funded'`, throw `Error`.
     3. Return `{ ...ledger, state: 'frozen', appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.
   - **`handleUnfreeze(ledger, event)`** (REQ-008, REQ-011, REQ-012):
     1. If `event.amountCents !== 0n`, throw `Error`.
     2. If `ledger.state !== 'frozen'`, throw `Error`.
     3. Return `{ ...ledger, state: 'funded', appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

---

## 5. Error-Handling Behavior

All invalid operations fail fast by throwing a standard `Error` with a descriptive message containing the offending value/state. No errors are swallowed, and no input state is mutated before or after throwing.

| Requirement | Condition | Thrown Error Message Pattern |
| :--- | :--- | :--- |
| REQ-002 | `openEscrow(principalCents)` with `principalCents <= 0n` | `principalCents must be greater than 0n; received ${principalCents}n` |
| REQ-004 | `release` or `refund` when `ledger.state !== 'funded'` | `Cannot ${event.action} funds while escrow is in '${ledger.state}' state` |
| REQ-005 | `release` or `refund` when `amountCents < 1n` or `amountCents > heldCents` | `Invalid ${event.action} amount ${event.amountCents}n: must be between 1n and heldCents (${ledger.heldCents}n)` |
| REQ-008 | `freeze` or `unfreeze` when `amountCents !== 0n` | `Action '${event.action}' requires amountCents of 0n; received ${event.amountCents}n` |
| REQ-010 | `freeze` when `ledger.state !== 'funded'` | `Cannot freeze escrow from '${ledger.state}' state; expected 'funded'` |
| REQ-012 | `unfreeze` when `ledger.state !== 'frozen'` | `Cannot unfreeze escrow from '${ledger.state}' state; expected 'frozen'` |
| Defensive | Unrecognized `event.action` at runtime | `Unsupported escrow action: ${String(event.action)}` |

---

## 6. Invariants & Correctness Guarantees

By structural induction over `openEscrow` and `applyEscrowEvent` (REQ-013, REQ-014):

1. **Strict Conservation**:
   - Base case (`openEscrow`): `principalCents + 0n + 0n === principalCents`.
   - Inductive step (`release` / `refund`): `heldCents` decreases by `amountCents` while `releasedCents` or `refundedCents` increases by the exact same `bigint` `amountCents`, so the sum is invariant.
   - `freeze` / `unfreeze` / duplicate replay: balances are untouched.
2. **Non-Negativity**:
   - Base case: `heldCents = principalCents > 0n`, `releasedCents = 0n`, `refundedCents = 0n`.
   - Inductive step: `1n <= amountCents <= heldCents` ensures `nextHeldCents >= 0n` and disbursement accumulators strictly increase.
3. **Closure Bijection (`state === 'closed' <=> heldCents === 0n`)**:
   - Base case: `heldCents > 0n` and `state === 'funded'`.
   - Inductive step: `state` transitions to `'closed'` if and only if `nextHeldCents === 0n`; once `'closed'`, no non-duplicate action can transition out of `'closed'` or alter `heldCents`.
4. **Snapshot Immutability**:
   - Every successful transition constructs a new ledger object and copies `appliedEventIds` via spread syntax `[...ledger.appliedEventIds, event.eventId]`. Input objects and arrays are never mutated.

---

## 7. Verification Strategy (`tests/escrow.test.ts`)

Tests use Node's built-in `node:test` runner and `node:assert/strict` assertions:

1. **Opening**: Positive principal (including values larger than `Number.MAX_SAFE_INTEGER`) and rejection of `0n` and negative `bigint` principals.
2. **Release & Refund**: Partial release, partial refund, mixed sequence leading to automatic closure (`heldCents === 0n`, `state === 'closed'`), and rejection of `0n`, negative, or `> heldCents` amounts.
3. **Freeze & Unfreeze**: Valid `funded -> frozen -> funded` cycle, rejection of non-zero `amountCents` (`1n`, `-1n`), and rejection of invalid state transitions (`freeze` while `frozen`/`closed`, `unfreeze` while `funded`/`closed`, `release`/`refund` while `frozen`/`closed`).
4. **Idempotency**: Replaying an already-applied `eventId` returns the exact ledger unchanged in `'funded'`, `'frozen'`, and `'closed'` states without duplicating `eventId` in `appliedEventIds`.
5. **Immutability & Conservation**: Asserting prior ledger snapshots and their `appliedEventIds` arrays remain deeply equal to their pre-call values after transitions, and asserting `heldCents + releasedCents + refundedCents === principalCents` after every step.
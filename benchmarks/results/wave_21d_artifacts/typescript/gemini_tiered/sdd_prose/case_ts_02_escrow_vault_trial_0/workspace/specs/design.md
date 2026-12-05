# Design Document: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Layout

The Escrow Ledger is a pure, stateless functional domain module implemented in Node-native TypeScript (`erasableSyntaxOnly`) with zero external runtime dependencies.

### File Layout
- `src/escrow.ts` — Public types, interfaces, immutable ledger constructor (`openEscrow`), and idempotent state-transition reducer (`applyEscrowEvent`).
- `tests/escrow.test.ts` — Unit and acceptance test suite using Node's built-in `node:test` and `node:assert/strict`.

### Runtime & TypeScript Constraints
- **Node-native TypeScript (`erasableSyntaxOnly`)**: Uses only type-erased constructs (`export type`, `export interface`, `readonly` modifiers, explicit parameter and return annotations). No `enum`, `namespace`, or constructor parameter properties.
- **Strict Type Safety**: No `any` anywhere in implementation or tests; all monetary fields and arithmetic use `bigint`.
- **Pure Functional / Immutable Design**: Neither `openEscrow` nor `applyEscrowEvent` mutates inputs or holds module-level mutable state. Every valid state transition returns a new `EscrowLedger` object with a newly allocated `appliedEventIds` array.

---

## 2. Public Types, Interfaces, and Function Signatures

All exported symbols in `src/escrow.ts` match `spec.md` verbatim:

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

## 3. State Machine & Dispatch Architecture

### Lifecycle State Transitions (for non-duplicate `eventId`)

| Current State | Action | Preconditions | Next State | Balance Effect |
| :--- | :--- | :--- | :--- | :--- |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `nextHeld === 0n` else `'funded'` | `heldCents -= amount`, `releasedCents += amount` |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `nextHeld === 0n` else `'funded'` | `heldCents -= amount`, `refundedCents += amount` |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` | Unchanged |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` | Unchanged |
| Any state | Any action | `eventId` already in `appliedEventIds` | Unchanged (returns `ledger`) | Unchanged (idempotent replay) |
| All other combinations | — | — | Throws `Error` | No mutation |

### Lookup-Table Action Dispatch
To maintain clean control flow without long `if/else if` chains (Article VI), `src/escrow.ts` uses a typed readonly handler lookup table keyed by `ActionKind`:

```ts
type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};
```

---

## 4. Algorithms & Control Flow

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n` (REQ-01, REQ-02). If `principalCents <= 0n`, throw a descriptive `Error` (e.g., `` `Principal amount must be greater than 0n, received ${principalCents.toString()}n` ``).
2. Return a new `EscrowLedger`:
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
1. **Idempotency Check First (REQ-03)**:
   - Check `if (ledger.appliedEventIds.includes(event.eventId))`.
   - If `true`, immediately return `ledger` unchanged without running state/amount validations and without appending `event.eventId`. This guarantees safe replay in `'funded'`, `'frozen'`, and `'closed'` states.
2. **Handler Lookup**:
   - Look up `const handler: ActionHandler | undefined = ACTION_HANDLERS[event.action];`.
   - If `handler === undefined` (defensive guard for untyped runtime callers), throw `new Error(\`Unsupported escrow action: ${String(event.action)}\`)`.
3. **Delegate to Action Handler**:
   - Return `handler(ledger, event)`.

### 4.3 Internal Action Handlers

#### `handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. If `event.amountCents !== 0n`, throw `Error` (REQ-04).
2. If `ledger.state !== 'funded'`, throw `Error` (REQ-06).
3. Return:
   ```ts
   return {
     ...ledger,
     state: 'frozen',
     appliedEventIds: [...ledger.appliedEventIds, event.eventId],
   };
   ```
   (REQ-05, REQ-14).

#### `handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. If `event.amountCents !== 0n`, throw `Error` (REQ-04).
2. If `ledger.state !== 'frozen'`, throw `Error` (REQ-08).
3. Return:
   ```ts
   return {
     ...ledger,
     state: 'funded',
     appliedEventIds: [...ledger.appliedEventIds, event.eventId],
   };
   ```
   (REQ-07, REQ-14).

#### Shared Helper: `validateDisbursement(ledger: EscrowLedger, event: EscrowEvent): void`
1. If `ledger.state !== 'funded'`, throw `Error` indicating disbursements require `'funded'` state (REQ-09).
2. If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw `Error` detailing the received amount and available `heldCents` (REQ-10).

#### `handleRelease(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. Call `validateDisbursement(ledger, event)`.
2. Compute `const nextHeldCents: bigint = ledger.heldCents - event.amountCents;`.
3. Compute `const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';`.
4. Return:
   ```ts
   return {
     ...ledger,
     heldCents: nextHeldCents,
     releasedCents: ledger.releasedCents + event.amountCents,
     state: nextState,
     appliedEventIds: [...ledger.appliedEventIds, event.eventId],
   };
   ```
   (REQ-11, REQ-13, REQ-14).

#### `handleRefund(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. Call `validateDisbursement(ledger, event)`.
2. Compute `const nextHeldCents: bigint = ledger.heldCents - event.amountCents;`.
3. Compute `const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';`.
4. Return:
   ```ts
   return {
     ...ledger,
     heldCents: nextHeldCents,
     refundedCents: ledger.refundedCents + event.amountCents,
     state: nextState,
     appliedEventIds: [...ledger.appliedEventIds, event.eventId],
   };
   ```
   (REQ-12, REQ-13, REQ-14).

---

## 5. Invariants & Exact Arithmetic Guarantees

1. **Principal Conservation (REQ-13)**:
   - At initialization: `heldCents + releasedCents + refundedCents === principalCents + 0n + 0n === principalCents`.
   - On `'freeze'` / `'unfreeze'`: all cent balances are copied unchanged.
   - On `'release'`: `heldCents` decreases by `amountCents` and `releasedCents` increases by `amountCents`, leaving the sum invariant.
   - On `'refund'`: `heldCents` decreases by `amountCents` and `refundedCents` increases by `amountCents`, leaving the sum invariant.
2. **Non-Negativity (REQ-13)**:
   - `principalCents > 0n` at open; `1n <= amountCents <= heldCents` on disbursements ensures `nextHeldCents >= 0n`, while `releasedCents` and `refundedCents` are monotonically non-decreasing from `0n`.
3. **Exact Integer Arithmetic**:
   - All quantities use native `bigint`; no `number` conversions or floating-point operations occur, preventing precision loss even for arbitrarily large cent amounts.
4. **Immutability (REQ-14)**:
   - Returned `EscrowLedger` instances are newly constructed objects and `appliedEventIds` is always cloned via spread `[...ledger.appliedEventIds, event.eventId]`. Failed operations throw before constructing any new state, leaving caller references untouched.

---

## 6. Error-Handling Behavior

All invalid operations throw standard JavaScript `Error` instances with clear, actionable messages:

| Condition | Requirement | Thrown Error Description |
| :--- | :--- | :--- |
| `openEscrow(principalCents <= 0n)` | REQ-02 | Principal must be strictly positive (`> 0n`). |
| `'freeze'` or `'unfreeze'` with `amountCents !== 0n` | REQ-04 | Freeze/unfreeze actions require `amountCents` to be `0n`. |
| `'freeze'` when `state !== 'funded'` | REQ-06 | Cannot freeze escrow unless state is `'funded'` (includes current state). |
| `'unfreeze'` when `state !== 'frozen'` | REQ-08 | Cannot unfreeze escrow unless state is `'frozen'` (includes current state). |
| `'release'` or `'refund'` when `state !== 'funded'` | REQ-09 | Cannot release/refund unless state is `'funded'` (includes current state). |
| `'release'` or `'refund'` with `amountCents < 1n` or `amountCents > heldCents` | REQ-10 | Disbursement amount must be between `1n` and `heldCents` inclusive. |
| Unknown `action` at runtime | Defensive | Unsupported escrow action. |

---

## 7. Verification Strategy (`tests/escrow.test.ts`)

Tests will be authored using `node:test` (`describe`, `it`) and `node:assert/strict` (`assert.deepEqual`, `assert.equal`, `assert.strictEqual`, `assert.throws`) and executed via Node's native TypeScript runner (`node --test tests/escrow.test.ts`).

Test coverage plan mapped to requirements:
- **Initialization (REQ-01, REQ-02)**: Positive principal (including large `bigint` values), zero principal (`0n`), and negative principal (`-500n`).
- **Disbursements & Auto-Close (REQ-09–REQ-13)**: Partial release, partial refund, mixed release+refund sequence reaching `0n` and transitioning to `'closed'`, single full release closing immediately, single full refund closing immediately, and principal conservation assertion after every step.
- **Freeze / Unfreeze Lifecycle (REQ-04–REQ-09)**: Freeze from `'funded'`, reject release/refund while `'frozen'`, unfreeze back to `'funded'`, subsequent release/refund succeeds, reject non-zero amounts (`1n`, `-1n`) on freeze/unfreeze, reject double-freeze (`'frozen'`), reject unfreeze on `'funded'`, reject any new event on `'closed'`.
- **Out-of-Bounds Amounts (REQ-10)**: Reject `0n`, negative amounts (`-100n`), and amounts exceeding `heldCents` (`heldCents + 1n`) for both `'release'` and `'refund'`.
- **Idempotency (REQ-03)**: Replaying an already-applied `eventId` in `'funded'`, `'frozen'`, and `'closed'` states returns the exact `ledger` reference/value unchanged without throwing or duplicating `eventId`.
- **Immutability (REQ-14)**: Verify prior `EscrowLedger` snapshots and their `appliedEventIds` arrays remain completely unchanged after subsequent valid and failing `applyEscrowEvent` calls.

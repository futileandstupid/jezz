# Design Document: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Layout

The Escrow Ledger feature is structured as a self-contained, zero-dependency, pure functional TypeScript module targeting Node-native TypeScript execution (`erasableSyntaxOnly`, strict typing, no `any`).

### File Layout
- `src/escrow.ts`: Public type definitions, pure ledger constructors/transitions (`openEscrow`, `applyEscrowEvent`), and internal action-dispatch table.
- `tests/escrow.test.ts`: Comprehensive unit and invariant test suite authored with `node:test` and `node:assert/strict`.

### Design Principles
1. **Node-Native TypeScript (`erasableSyntaxOnly`)**: Uses string literal union `type` aliases and `readonly` `interface` declarations exclusively. Avoids `enum`, namespaces, decorators, parameter properties, and `any`.
2. **Exact Integer Arithmetic (`bigint`)**: Every monetary value (`principalCents`, `heldCents`, `releasedCents`, `refundedCents`, `amountCents`) is typed as `bigint`. No `number` conversions or floating-point operations occur anywhere.
3. **Strict Immutability**: All exported interfaces declare `readonly` properties, `appliedEventIds` is typed as `readonly string[]`, and every state transition constructs a fresh `EscrowLedger` object and a fresh `appliedEventIds` array (`[...ledger.appliedEventIds, event.eventId]`) without mutating inputs.
4. **Table-Driven Dispatch (Cohesion & Clean Control Flow)**: Action handling in `applyEscrowEvent` is dispatched through a typed `Readonly<Record<ActionKind, ActionHandler>>` lookup table rather than an `if / else if` chain.
5. **Idempotency-First Pipeline**: Duplicate `eventId` detection executes before any state or amount validation so retried messages are safely no-ops in all states (`'funded'`, `'frozen'`, `'closed'`).

---

## 2. Exact Public API & Type Definitions (`src/escrow.ts`)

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

## 3. Algorithms & State Transition Logic

### 3.1 `openEscrow(principalCents: bigint): EscrowLedger`

1. **Validate Principal (REQ-02)**:
   - If `principalCents <= 0n`, throw `new Error('Escrow principalCents must be strictly positive (> 0n)')`.
2. **Construct Initial Snapshot (REQ-01)**:
   - Return a new `EscrowLedger`:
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
   - Invariant check: `heldCents + releasedCents + refundedCents === principalCents + 0n + 0n === principalCents`, and `state === 'funded'` with `heldCents > 0n`.

### 3.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`

1. **Idempotency Guard (REQ-03)**:
   - Check `if (ledger.appliedEventIds.includes(event.eventId))`.
   - If `true`, immediately return `ledger` unchanged without throwing, regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`) or `event.action` / `event.amountCents`.
2. **Lookup Table Dispatch**:
   - Resolve `const handler: ActionHandler | undefined = ACTION_HANDLERS[event.action];`.
   - If `handler === undefined` (defensive guard against untyped runtime callers), throw `new Error(\`Unsupported escrow action: \${String(event.action)}\`)`.
   - Return `handler(ledger, event)`.

### 3.3 Action Handlers (`ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>`)

#### Shared Internal Helpers
- `appendEventId(ledger: EscrowLedger, eventId: string): readonly string[]`
  - Returns `[...ledger.appliedEventIds, eventId]` to guarantee input immutability (REQ-14).
- `assertFundedForDisbursement(ledger: EscrowLedger, event: EscrowEvent): void`
  - If `ledger.state !== 'funded'`, throw `new Error(\`Cannot apply '\${event.action}' when escrow state is '\${ledger.state}'\`)` (REQ-09).
  - If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw `new Error(\`Invalid '\${event.action}' amount \${event.amountCents}: must be between 1n and heldCents (\${ledger.heldCents})\`)` (REQ-10).
- `assertZeroAmountForHoldAction(event: EscrowEvent): void`
  - If `event.amountCents !== 0n`, throw `new Error(\`Action '\${event.action}' requires amountCents === 0n, received \${event.amountCents}\`)` (REQ-04).

#### Handler Definitions

1. **`release` (REQ-09, REQ-10, REQ-11)**:
   - Call `assertFundedForDisbursement(ledger, event)`.
   - Compute `const nextHeldCents = ledger.heldCents - event.amountCents;`.
   - Compute `const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';`.
   - Return:
     ```ts
     {
       principalCents: ledger.principalCents,
       heldCents: nextHeldCents,
       releasedCents: ledger.releasedCents + event.amountCents,
       refundedCents: ledger.refundedCents,
       state: nextState,
       appliedEventIds: appendEventId(ledger, event.eventId),
     }
     ```

2. **`refund` (REQ-09, REQ-10, REQ-12)**:
   - Call `assertFundedForDisbursement(ledger, event)`.
   - Compute `const nextHeldCents = ledger.heldCents - event.amountCents;`.
   - Compute `const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';`.
   - Return:
     ```ts
     {
       principalCents: ledger.principalCents,
       heldCents: nextHeldCents,
       releasedCents: ledger.releasedCents,
       refundedCents: ledger.refundedCents + event.amountCents,
       state: nextState,
       appliedEventIds: appendEventId(ledger, event.eventId),
     }
     ```

3. **`freeze` (REQ-04, REQ-05, REQ-06)**:
   - Call `assertZeroAmountForHoldAction(event)`.
   - If `ledger.state !== 'funded'`, throw `new Error(\`Cannot freeze escrow in state '\${ledger.state}'\`)`.
   - Return:
     ```ts
     {
       principalCents: ledger.principalCents,
       heldCents: ledger.heldCents,
       releasedCents: ledger.releasedCents,
       refundedCents: ledger.refundedCents,
       state: 'frozen',
       appliedEventIds: appendEventId(ledger, event.eventId),
     }
     ```

4. **`unfreeze` (REQ-04, REQ-07, REQ-08)**:
   - Call `assertZeroAmountForHoldAction(event)`.
   - If `ledger.state !== 'frozen'`, throw `new Error(\`Cannot unfreeze escrow in state '\${ledger.state}'\`)`.
   - Return:
     ```ts
     {
       principalCents: ledger.principalCents,
       heldCents: ledger.heldCents,
       releasedCents: ledger.releasedCents,
       refundedCents: ledger.refundedCents,
       state: 'funded',
       appliedEventIds: appendEventId(ledger, event.eventId),
     }
     ```

### 3.4 State Machine Diagram

```mermaid
stateDiagram-v2
    [*] --> funded : openEscrow(principalCents > 0n)
    funded --> funded : release / refund (1n <= amt < heldCents)
    funded --> closed : release / refund (amt === heldCents)
    funded --> frozen : freeze (amt === 0n)
    frozen --> funded : unfreeze (amt === 0n)
    funded --> funded : duplicate eventId (no-op)
    frozen --> frozen : duplicate eventId (no-op)
    closed --> closed : duplicate eventId (no-op)
```

---

## 4. Invariant Preservation & Complexity

### Financial Conservation Invariant (REQ-13)
By structural induction over all ledger transitions:
- **Base Case (`openEscrow`)**: `heldCents = P > 0n`, `releasedCents = 0n`, `refundedCents = 0n`, `state = 'funded'`. Thus `heldCents + releasedCents + refundedCents === P`, and `state === 'closed'` is `false` while `heldCents === 0n` is `false`.
- **Inductive Step (`applyEscrowEvent`)**:
  - Duplicate `eventId`: returns `ledger` unchanged; invariants hold.
  - `freeze` / `unfreeze`: balances are unchanged, and transitions occur only between `'funded'` and `'frozen'` where `heldCents > 0n`; invariants hold.
  - `release`: `nextHeldCents = heldCents - A`, `nextReleasedCents = releasedCents + A`, `refundedCents` unchanged. Sum changes by `-A + A = 0n`. Since `1n <= A <= heldCents`, `nextHeldCents >= 0n`, and `nextState === 'closed'` iff `nextHeldCents === 0n`.
  - `refund`: `nextHeldCents = heldCents - A`, `nextRefundedCents = refundedCents + A`, `releasedCents` unchanged. Sum changes by `-A + A = 0n`. Since `1n <= A <= heldCents`, `nextHeldCents >= 0n`, and `nextState === 'closed'` iff `nextHeldCents === 0n`.

### Time & Space Complexity
- `openEscrow`: $O(1)$ time and space.
- `applyEscrowEvent`: $O(N)$ time and space where $N = \text{ledger.appliedEventIds.length}$ due to linear duplicate scan (`includes`) and immutable array copy (`[...ledger.appliedEventIds, eventId]`). Because each escrow lifecycle typically has a small bounded number of events, this keeps the ledger representation plain, serializable, and pure without hidden mutable caches.

---

## 5. Error-Handling Behavior

All invalid inputs fail fast by throwing a standard `Error` with a descriptive message containing the offending condition/value. No errors are silently swallowed.

| Trigger Condition | Requirement | Behavior |
| --- | --- | --- |
| `openEscrow(principalCents)` with `principalCents <= 0n` | REQ-02 | Throws `Error` explaining `principalCents` must be `> 0n`. |
| Duplicate `event.eventId` in `ledger.appliedEventIds` | REQ-03 | Does **not** throw; returns `ledger` unchanged. |
| `'freeze'` or `'unfreeze'` with `amountCents !== 0n` | REQ-04 | Throws `Error` explaining hold actions require `0n`. |
| `'freeze'` when `ledger.state !== 'funded'` (`'frozen'` or `'closed'`) | REQ-06 | Throws `Error` naming current invalid state. |
| `'unfreeze'` when `ledger.state !== 'frozen'` (`'funded'` or `'closed'`) | REQ-08 | Throws `Error` naming current invalid state. |
| `'release'` or `'refund'` when `ledger.state !== 'funded'` (`'frozen'` or `'closed'`) | REQ-09 | Throws `Error` naming action and current invalid state. |
| `'release'` or `'refund'` with `amountCents < 1n` or `amountCents > ledger.heldCents` | REQ-10 | Throws `Error` naming action, amount, and valid range `[1n, heldCents]`. |
| Unknown `action` passed at runtime | Defensive | Throws `Error` naming unsupported action. |

---

## 6. Verification Strategy (`tests/escrow.test.ts`)

Author unit tests using `node:test` (`describe`, `it`) and `node:assert/strict` covering all EARS requirements and acceptance scenarios:

1. **Opening (`openEscrow`)**:
   - Positive `principalCents` (e.g., `10_000n`, `1n`, large `bigint` exceeding `Number.MAX_SAFE_INTEGER`) initializes `'funded'` ledger with exact balances and empty `appliedEventIds`.
   - `0n` and negative `bigint` principals (`-1n`, `-500n`) throw descriptive `Error`.
2. **Release & Refund Flows**:
   - Partial release keeps state `'funded'` and conserves principal.
   - Full release transitions state to `'closed'` with `heldCents === 0n`.
   - Mixed partial release + partial/full refund closes escrow when `heldCents` reaches `0n`.
   - Out-of-range amounts (`0n`, `-1n`, `heldCents + 1n`) throw `Error` for both `'release'` and `'refund'`.
3. **Freeze & Unfreeze Flows**:
   - `'freeze'` on `'funded'` with `0n` transitions to `'frozen'` without altering balances.
   - `'unfreeze'` on `'frozen'` with `0n` transitions back to `'funded'` and allows subsequent release/refund.
   - Non-zero amounts (`1n`, `-1n`) on `'freeze'` or `'unfreeze'` throw `Error`.
   - Invalid state transitions (`'freeze'` while `'frozen'`/`'closed'`, `'unfreeze'` while `'funded'`/`'closed'`, `'release'`/`'refund'` while `'frozen'`/`'closed'`) throw `Error`.
4. **Idempotency**:
   - Replaying an already-applied `eventId` in `'funded'`, `'frozen'`, and `'closed'` states returns `ledger` unchanged without throwing, even if the replayed event carries a different action or amount.
5. **Immutability & Conservation Invariant**:
   - Verify original `ledger` properties and `appliedEventIds` array remain unmodified after every transition.
   - Assert `heldCents + releasedCents + refundedCents === principalCents` and `(state === 'closed') === (heldCents === 0n)` across multi-step sequences.

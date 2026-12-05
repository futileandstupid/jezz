# Design: Escrow Ledger State Machine (`src/escrow.ts`)

## 1. Architecture & Module Layout

This design implements an immutable, exact-integer (`bigint`) escrow ledger state machine targeting Node-native TypeScript (`erasableSyntaxOnly`).

### File Layout
- `src/escrow.ts`: Public types, interfaces, action-dispatch lookup table, internal transition handlers, and exported pure functions (`openEscrow`, `applyEscrowEvent`).
- `tests/escrow.test.ts`: Comprehensive `node:test` + `node:assert/strict` verification suite covering all EARS requirements, state transitions, invariants, immutability, and error conditions.

### Node-Native TypeScript (`erasableSyntaxOnly`) Constraints
- Use string literal union `type` aliases (`EscrowState`, `ActionKind`) rather than `enum`.
- Annotate all function parameters, return types, and internal helper signatures explicitly; forbid `any`.
- Mark all interface properties and array fields `readonly`.
- Avoid TypeScript-only runtime constructs (namespaces, decorators, parameter properties).
- Use `bigint` exclusively for all monetary cent values (zero `number` / floating-point arithmetic).

---

## 2. Public Types & Function Signatures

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
  event: EscrowEvent,
): EscrowLedger;
```

---

## 3. State Machine & Action Dispatch Design

### 3.1 State Transition Table

| Current State | Action | Amount Constraint | Next State | Balance Effect |
| --- | --- | --- | --- | --- |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amount`, `releasedCents += amount` |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amount`, `refundedCents += amount` |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` | Unchanged |
| `'funded'` | `'unfreeze'` | — | **Throws `Error`** | — |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` | Unchanged |
| `'frozen'` | `'release'` / `'refund'` / `'freeze'` | — | **Throws `Error`** | — |
| `'closed'` | Any new `eventId` | — | **Throws `Error`** | — |
| Any state | Any action with duplicate `eventId` | Ignored (already applied) | Unchanged (`ledger`) | Unchanged (`ledger`) |

### 3.2 Action-Dispatch Lookup Table

Per `REQ-INV-04` and Article VI, action routing uses a strongly typed lookup table instead of an `if / else if` chain:

```ts
type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};
```

Runtime lookup uses `Object.hasOwn(ACTION_HANDLERS, event.action)` before indexing `ACTION_HANDLERS[event.action]`. This prevents prototype-chain keys (e.g., `'toString'`, `'constructor'`) or invalid runtime strings from resolving to non-handler values.

---

## 4. Algorithms & Control Flow

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`

1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new Error(...)` describing that `principalCents` must be greater than `0n` (`REQ-OPEN-02`).
2. Return a new `EscrowLedger` (`REQ-OPEN-01`):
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

1. **Idempotency check first (`REQ-IDEM-01`):**
   - Check `ledger.appliedEventIds.includes(event.eventId)`.
   - If `true`, return `ledger` immediately without mutating or throwing, regardless of whether `ledger.state` is `'funded'`, `'frozen'`, or `'closed'`.
2. **Event ID validation (`REQ-VAL-01`):**
   - Check `event.eventId.trim().length === 0`.
   - If empty or whitespace-only, throw `new Error('eventId must be a non-empty string')`.
3. **Action dispatch lookup (`REQ-VAL-02`):**
   - Verify `Object.hasOwn(ACTION_HANDLERS, event.action)`.
   - If `false`, throw `new Error(\`Unknown escrow action: ${String(event.action)}\`)`.
4. **Execute handler:**
   - Invoke `ACTION_HANDLERS[event.action](ledger, event)` and return the resulting new `EscrowLedger`.

### 4.3 Internal Action Handlers

#### Shared Disbursement Validation (`assertDisbursementAllowed`)
Used by both `handleRelease` and `handleRefund`:
1. If `ledger.state !== 'funded'`, throw `new Error(\`Cannot ${event.action} funds when escrow is ${ledger.state}\`)` (`REQ-REL-01`, `REQ-REF-01`).
2. If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw `new Error(\`Invalid ${event.action} amount ${event.amountCents.toString()}: must be between 1 and ${ledger.heldCents.toString()}\`)` (`REQ-REL-02`, `REQ-REF-02`).

#### `handleRelease(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. Call `assertDisbursementAllowed(ledger, event)`.
2. Compute:
   - `nextHeldCents = ledger.heldCents - event.amountCents`
   - `nextReleasedCents = ledger.releasedCents + event.amountCents`
   - `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`
3. Return a new `EscrowLedger` (`REQ-REL-03`):
   ```ts
   return {
     principalCents: ledger.principalCents,
     heldCents: nextHeldCents,
     releasedCents: nextReleasedCents,
     refundedCents: ledger.refundedCents,
     state: nextState,
     appliedEventIds: [...ledger.appliedEventIds, event.eventId],
   };
   ```

#### `handleRefund(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. Call `assertDisbursementAllowed(ledger, event)`.
2. Compute:
   - `nextHeldCents = ledger.heldCents - event.amountCents`
   - `nextRefundedCents = ledger.refundedCents + event.amountCents`
   - `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`
3. Return a new `EscrowLedger` (`REQ-REF-03`):
   ```ts
   return {
     principalCents: ledger.principalCents,
     heldCents: nextHeldCents,
     releasedCents: ledger.releasedCents,
     refundedCents: nextRefundedCents,
     state: nextState,
     appliedEventIds: [...ledger.appliedEventIds, event.eventId],
   };
   ```

#### `handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. If `event.amountCents !== 0n`, throw `new Error(\`Freeze amount must be 0n, received ${event.amountCents.toString()}\`)` (`REQ-FRZ-01`).
2. If `ledger.state !== 'funded'`, throw `new Error(\`Cannot freeze escrow in state '${ledger.state}'\`)` (`REQ-FRZ-03`).
3. Return a new `EscrowLedger` with `state: 'frozen'`, unchanged cent balances, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]` (`REQ-FRZ-02`).

#### `handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. If `event.amountCents !== 0n`, throw `new Error(\`Unfreeze amount must be 0n, received ${event.amountCents.toString()}\`)` (`REQ-UNFRZ-01`).
2. If `ledger.state !== 'frozen'`, throw `new Error(\`Cannot unfreeze escrow in state '${ledger.state}'\`)` (`REQ-UNFRZ-03`).
3. Return a new `EscrowLedger` with `state: 'funded'`, unchanged cent balances, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]` (`REQ-UNFRZ-02`).

---

## 5. Invariants & Immutability Guarantees

1. **Exact Conservation (`REQ-INV-01`):**
   - Base case (`openEscrow`): `heldCents + releasedCents + refundedCents = principalCents + 0n + 0n = principalCents`.
   - `release(a)`: `(heldCents - a) + (releasedCents + a) + refundedCents = heldCents + releasedCents + refundedCents = principalCents`.
   - `refund(a)`: `(heldCents - a) + releasedCents + (refundedCents + a) = heldCents + releasedCents + refundedCents = principalCents`.
   - `freeze` / `unfreeze` / idempotent replay: balances unchanged.
   - Because all values are `bigint`, arbitrary-precision principals (including values exceeding `Number.MAX_SAFE_INTEGER`) never lose precision.
2. **Closure Consistency (`REQ-INV-02`):**
   - `openEscrow` requires `principalCents > 0n`, so initial `heldCents > 0n` and `state === 'funded'`.
   - `release` and `refund` set `state = nextHeldCents === 0n ? 'closed' : 'funded'`, and disallow `amountCents > heldCents`, ensuring `heldCents >= 0n` and `state === 'closed' <=> heldCents === 0n`.
3. **Strict Immutability (`REQ-INV-03`):**
   - Every state-changing transition returns a freshly allocated `EscrowLedger` object and a freshly allocated `appliedEventIds` array via spread (`[...ledger.appliedEventIds, event.eventId]`).
   - Input `ledger` and `ledger.appliedEventIds` are never mutated, and failed transitions throw before allocating or mutating anything.

---

## 6. Error-Handling Matrix

| Condition | Function | Requirement | Behavior |
| --- | --- | --- | --- |
| `principalCents <= 0n` (`0n`, negative) | `openEscrow` | `REQ-OPEN-02` | Throws descriptive `Error` |
| Empty or whitespace-only `eventId` (not already applied) | `applyEscrowEvent` | `REQ-VAL-01` | Throws descriptive `Error` |
| Unknown or prototype-key `event.action` at runtime | `applyEscrowEvent` | `REQ-VAL-02` | Throws descriptive `Error` |
| `action === 'freeze'` and `amountCents !== 0n` | `applyEscrowEvent` | `REQ-FRZ-01` | Throws descriptive `Error` |
| `action === 'freeze'` and `state !== 'funded'` (`'frozen'` or `'closed'`) | `applyEscrowEvent` | `REQ-FRZ-03` | Throws descriptive `Error` |
| `action === 'unfreeze'` and `amountCents !== 0n` | `applyEscrowEvent` | `REQ-UNFRZ-01` | Throws descriptive `Error` |
| `action === 'unfreeze'` and `state !== 'frozen'` (`'funded'` or `'closed'`) | `applyEscrowEvent` | `REQ-UNFRZ-03` | Throws descriptive `Error` |
| `action === 'release'` and `state !== 'funded'` (`'frozen'` or `'closed'`) | `applyEscrowEvent` | `REQ-REL-01` | Throws descriptive `Error` |
| `action === 'release'` and `amountCents < 1n` or `amountCents > heldCents` | `applyEscrowEvent` | `REQ-REL-02` | Throws descriptive `Error` |
| `action === 'refund'` and `state !== 'funded'` (`'frozen'` or `'closed'`) | `applyEscrowEvent` | `REQ-REF-01` | Throws descriptive `Error` |
| `action === 'refund'` and `amountCents < 1n` or `amountCents > heldCents` | `applyEscrowEvent` | `REQ-REF-02` | Throws descriptive `Error` |

---

## 7. Verification Strategy (`tests/escrow.test.ts`)

Author unit tests using `node:test` (`describe`, `it`) and `node:assert/strict` covering:
1. **Opening escrows:** positive principal (including `1n` and `bigint` > `Number.MAX_SAFE_INTEGER`), rejection of `0n` and negative principals.
2. **Disbursements & conservation:** partial release, partial refund, mixed release + final refund closing the ledger, full single release closing the ledger, full single refund closing the ledger, verifying `heldCents + releasedCents + refundedCents === principalCents` after every step.
3. **Freeze/unfreeze lifecycle:** `'funded' -> 'frozen' -> 'funded'`, followed by release/refund to `'closed'`; rejection of non-zero amounts (`1n`, `-1n`) and invalid source states (`'frozen'` freeze, `'funded'` unfreeze, `'closed'` freeze/unfreeze).
4. **Disbursement guards:** rejection of `release`/`refund` while `'frozen'` or `'closed'`, and rejection of `0n`, negative, or `> heldCents` amounts.
5. **Idempotency:** replaying an already-applied `eventId` in `'funded'`, `'frozen'`, and `'closed'` states returns the exact unchanged `ledger` without throwing or duplicating `eventId`.
6. **Validation & immutability:** empty/whitespace `eventId` rejection, runtime unknown action (including `'toString'`) rejection, and asserting original `ledger` and `appliedEventIds` remain unchanged after both successful and failing calls.

# Design: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture Overview

The escrow ledger is implemented as a pure, stateless functional module in Node-native TypeScript (`erasableSyntaxOnly`) with zero external runtime dependencies.

### Module Layout

| File | Responsibility |
| --- | --- |
| `src/escrow.ts` | Public domain types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`), `openEscrow`, `applyEscrowEvent`, and internal action-handler lookup table + validation helpers. |
| `tests/escrow.test.ts` | Unit and edge-case test suite using `node:test` and `node:assert/strict` verifying all EARS requirements and acceptance scenarios. |

### Design Principles

- **Node-native TypeScript (`erasableSyntaxOnly`)**: Uses string literal union types rather than `enum`, avoids `namespace` and parameter properties, explicitly annotates all parameters and return types, and prohibits `any` (`REQ-TS-01`).
- **Immutability**: `EscrowLedger` and `EscrowEvent` expose exclusively `readonly` fields (`appliedEventIds: readonly string[]`). Every state-changing event constructs a new `EscrowLedger` and a new `appliedEventIds` array via spread copying (`REQ-INV-03`).
- **Exact `bigint` Arithmetic**: All cent quantities and comparisons use `bigint` literals (`0n`, `1n`) with no JavaScript `number` conversions (`REQ-INV-02`).
- **Table-Driven Action Dispatch**: `applyEscrowEvent` dispatches to cohesive per-action handlers through a `Readonly<Record<ActionKind, ActionHandler>>` lookup table rather than an `if/else` chain (`REQ-ARCH-01`).

---

## 2. Public API & Type Definitions (`src/escrow.ts`)

All exported identifiers, property names, and signatures match `spec.md` verbatim:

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

### Internal Types & Structures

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

## 3. State Machine & Transition Matrix

| Current State | `'release'` (`1n <= amt <= held`) | `'refund'` (`1n <= amt <= held`) | `'freeze'` (`amt === 0n`) | `'unfreeze'` (`amt === 0n`) | Duplicate `eventId` |
| --- | --- | --- | --- | --- | --- |
| `'funded'` | `'funded'` if `held - amt > 0n`, else `'closed'` | `'funded'` if `held - amt > 0n`, else `'closed'` | `'frozen'` | Throws `Error` | Returns `ledger` unchanged |
| `'frozen'` | Throws `Error` | Throws `Error` | Throws `Error` | `'funded'` | Returns `ledger` unchanged |
| `'closed'` | Throws `Error` | Throws `Error` | Throws `Error` | Throws `Error` | Returns `ledger` unchanged |

---

## 4. Algorithms & Control Flow

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`

1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw a descriptive `RangeError` (`REQ-OPEN-02`).
2. Return a new `EscrowLedger` snapshot (`REQ-OPEN-01`):
   - `principalCents`
   - `heldCents: principalCents`
   - `releasedCents: 0n`
   - `refundedCents: 0n`
   - `state: 'funded'`
   - `appliedEventIds: []`

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`

1. **Idempotency Short-Circuit (First Check)** (`REQ-IDEM-01`):
   - If `ledger.appliedEventIds.includes(event.eventId)` is `true`, immediately return `ledger` unchanged.
   - Executing this check before state, amount, or action validation guarantees duplicate events never throw and never re-apply regardless of current `ledger.state`, `event.action`, or `event.amountCents`.
2. **Action Lookup & Dispatch** (`REQ-ARCH-01`):
   - Verify `Object.hasOwn(ACTION_HANDLERS, event.action)` to guard against invalid runtime values or prototype properties; if absent, throw a descriptive `RangeError`.
   - Invoke `ACTION_HANDLERS[event.action](ledger, event)` and return the resulting `EscrowLedger`.

### 4.3 Internal Validation Helpers

- `assertState(ledger: EscrowLedger, expectedState: EscrowState, action: ActionKind): void`
  - Throws `Error` if `ledger.state !== expectedState`.
- `assertZeroAmount(amountCents: bigint, action: ActionKind): void`
  - Throws `RangeError` if `amountCents !== 0n`.
- `assertDisbursementAmount(ledger: EscrowLedger, amountCents: bigint, action: ActionKind): void`
  - Throws `RangeError` if `amountCents < 1n || amountCents > ledger.heldCents`.

### 4.4 Action Handlers

- **`handleRelease(ledger, event)`** (`REQ-DISB-01`, `REQ-DISB-02`, `REQ-DISB-03`):
  1. `assertState(ledger, 'funded', 'release')`.
  2. `assertDisbursementAmount(ledger, event.amountCents, 'release')`.
  3. Compute `const nextHeldCents: bigint = ledger.heldCents - event.amountCents;`.
  4. Compute `const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';`.
  5. Return:
     ```ts
     {
       principalCents: ledger.principalCents,
       heldCents: nextHeldCents,
       releasedCents: ledger.releasedCents + event.amountCents,
       refundedCents: ledger.refundedCents,
       state: nextState,
       appliedEventIds: [...ledger.appliedEventIds, event.eventId],
     }
     ```

- **`handleRefund(ledger, event)`** (`REQ-DISB-01`, `REQ-DISB-02`, `REQ-DISB-04`):
  1. `assertState(ledger, 'funded', 'refund')`.
  2. `assertDisbursementAmount(ledger, event.amountCents, 'refund')`.
  3. Compute `const nextHeldCents: bigint = ledger.heldCents - event.amountCents;`.
  4. Compute `const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';`.
  5. Return:
     ```ts
     {
       principalCents: ledger.principalCents,
       heldCents: nextHeldCents,
       releasedCents: ledger.releasedCents,
       refundedCents: ledger.refundedCents + event.amountCents,
       state: nextState,
       appliedEventIds: [...ledger.appliedEventIds, event.eventId],
     }
     ```

- **`handleFreeze(ledger, event)`** (`REQ-FREEZE-01`, `REQ-FREEZE-02`, `REQ-FREEZE-03`):
  1. `assertZeroAmount(event.amountCents, 'freeze')`.
  2. `assertState(ledger, 'funded', 'freeze')`.
  3. Return `{ ...ledger, state: 'frozen', appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

- **`handleUnfreeze(ledger, event)`** (`REQ-UNFREEZE-01`, `REQ-UNFREEZE-02`, `REQ-UNFREEZE-03`):
  1. `assertZeroAmount(event.amountCents, 'unfreeze')`.
  2. `assertState(ledger, 'frozen', 'unfreeze')`.
  3. Return `{ ...ledger, state: 'funded', appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

### 4.5 Conservation Invariant Proof (`REQ-INV-01`)

Let $I(L) \equiv (L.\text{heldCents} + L.\text{releasedCents} + L.\text{refundedCents} = L.\text{principalCents})$ with $L.\text{heldCents} \ge 0\text{n}$.

- **Base case** (`openEscrow(P)`, $P > 0\text{n}$): $P + 0\text{n} + 0\text{n} = P$ and $L.\text{heldCents} = P > 0\text{n}$.
- **Inductive step**:
  - Duplicate `eventId`: returns $L$, preserving $I(L)$.
  - `'freeze'` / `'unfreeze'`: all cent fields unchanged, preserving $I(L)$.
  - `'release'` of $A$ ($1\text{n} \le A \le L.\text{heldCents}$): $(L.\text{heldCents} - A) + (L.\text{releasedCents} + A) + L.\text{refundedCents} = L.\text{principalCents}$, and $L.\text{heldCents} - A \ge 0\text{n}$.
  - `'refund'` of $A$ ($1\text{n} \le A \le L.\text{heldCents}$): $(L.\text{heldCents} - A) + L.\text{releasedCents} + (L.\text{refundedCents} + A) = L.\text{principalCents}$, and $L.\text{heldCents} - A \ge 0\text{n}$.

Because all arithmetic is performed on arbitrary-precision `bigint` values, overflow and floating-point rounding cannot occur.

---

## 5. Error-Handling Behavior

All invalid operations fail fast by throwing standard `Error` or `RangeError` (a subclass of `Error`) instances without mutating the input `ledger`:

| Condition | Error Type | Requirement | Descriptive Message Pattern |
| --- | --- | --- | --- |
| `openEscrow(principalCents <= 0n)` | `RangeError` | `REQ-OPEN-02` | `Principal must be greater than 0n cents; received ${principalCents}n.` |
| `'freeze'` with `amountCents !== 0n` | `RangeError` | `REQ-FREEZE-01` | `Action "freeze" requires amountCents === 0n; received ${amountCents}n.` |
| `'freeze'` when `state !== 'funded'` | `Error` | `REQ-FREEZE-03` | `Cannot apply "freeze" while escrow is in "${ledger.state}" state; expected "funded".` |
| `'unfreeze'` with `amountCents !== 0n` | `RangeError` | `REQ-UNFREEZE-01` | `Action "unfreeze" requires amountCents === 0n; received ${amountCents}n.` |
| `'unfreeze'` when `state !== 'frozen'` | `Error` | `REQ-UNFREEZE-03` | `Cannot apply "unfreeze" while escrow is in "${ledger.state}" state; expected "frozen".` |
| `'release'` or `'refund'` when `state !== 'funded'` | `Error` | `REQ-DISB-01` | `Cannot apply "${action}" while escrow is in "${ledger.state}" state; expected "funded".` |
| `'release'` or `'refund'` when `amountCents < 1n` or `amountCents > heldCents` | `RangeError` | `REQ-DISB-02` | `Action "${action}" requires 1n <= amountCents <= ${ledger.heldCents}n; received ${amountCents}n.` |
| Unknown runtime `event.action` | `RangeError` | Defensive | `Unsupported escrow action: "${String(event.action)}".` |

---

## 6. Verification & Test Plan (`tests/escrow.test.ts`)

Tests will be implemented with `node:test` (`describe`, `it`) and `node:assert/strict`, importing from `'../src/escrow.ts'` so they run natively with Node's TypeScript type-stripping (`node --test tests/escrow.test.ts`).

### Test Suites

1. **`openEscrow`**:
   - Valid positive principal (`10000n` and a large `bigint` > `Number.MAX_SAFE_INTEGER`, e.g., `900719925474099300n`).
   - Rejects `0n` and negative principals (`-1n`, `-500n`).
2. **Disbursements (`release` & `refund`)**:
   - Partial release keeps state `'funded'`, conserves principal, and preserves immutability of prior ledger.
   - Mixed partial refund + remaining release closes escrow (`heldCents === 0n`, `state === 'closed'`) and conserves principal.
   - Full single-step refund and full single-step release immediately transition to `'closed'`.
   - Large `bigint` disbursements (> `2^53`) preserve exact cent conservation.
   - Rejects `amountCents` of `0n`, `-10n`, and `heldCents + 1n`.
   - Rejects `'release'` and `'refund'` in `'frozen'` and `'closed'` states.
3. **Freeze & Unfreeze**:
   - `'freeze'` transitions `'funded'` -> `'frozen'` with unchanged balances.
   - `'unfreeze'` transitions `'frozen'` -> `'funded'` with unchanged balances and re-enables disbursements.
   - Rejects non-zero `amountCents` (`1n`, `-1n`) for both `'freeze'` and `'unfreeze'`.
   - Rejects `'freeze'` in `'frozen'` and `'closed'` states; rejects `'unfreeze'` in `'funded'` and `'closed'` states.
4. **Idempotency & Immutability**:
   - Replaying an already-applied `eventId` returns the exact `ledger` reference unchanged in `'funded'`, `'frozen'`, and `'closed'` states (even if the replayed payload carries a different `action` or `amountCents`).
   - Prior `EscrowLedger` snapshots and their `appliedEventIds` arrays remain unmutated after valid and failing `applyEscrowEvent` calls.

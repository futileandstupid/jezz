# design.md
# Design: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Layout

The escrow ledger is implemented as a pure, stateless, deterministic state-machine module in Node-native TypeScript (`erasableSyntaxOnly` compatible).

- **`src/escrow.ts`**: Exports all public types, interfaces, and state-transition functions (`openEscrow`, `applyEscrowEvent`). Contains no mutable module-level state, no classes with parameter properties, and no TypeScript `enum` declarations (using string literal union types to satisfy `erasableSyntaxOnly`).
- **`tests/escrow.test.ts`**: Unit and scenario test suite authored with `node:test` and `node:assert/strict`, verifying all EARS requirements (`REQ-001` through `REQ-014`), conservation invariants, error paths, and immutability.

### Design Principles
- **Exact Integer Arithmetic**: All monetary amounts use `bigint` cents (`0n`, `1n`, etc.). No `number` or floating-point arithmetic is used anywhere.
- **Immutability**: Both `EscrowEvent` and `EscrowLedger` use `readonly` properties and `readonly string[]` for `appliedEventIds`. Every transition returns a newly allocated `EscrowLedger` and a new `appliedEventIds` array (`[...ledger.appliedEventIds, event.eventId]`), leaving input objects untouched.
- **Table-Driven Dispatch**: Action handling in `applyEscrowEvent` uses a typed `Record<ActionKind, ActionHandler>` lookup table rather than long `if/else if` chains, keeping each transition handler small, cohesive, and single-purpose.

---

## 2. Public Type & Function Definitions

Module: `src/escrow.ts`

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
type ActionHandler = (
  ledger: EscrowLedger,
  event: EscrowEvent,
) => EscrowLedger;
```

---

## 3. State Machine & Transition Matrix

| Current `state` | `action` | Preconditions | Next `state` | Balance & Ledger Effect |
| :--- | :--- | :--- | :--- | :--- |
| Any (`funded`, `frozen`, `closed`) | Any | `event.eventId` in `ledger.appliedEventIds` | Unchanged | Returns `ledger` unchanged (idempotent replay, `REQ-004`) |
| `funded` | `release` | `1n <= amountCents <= ledger.heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amountCents`, `releasedCents += amountCents`, append `eventId` |
| `funded` | `refund` | `1n <= amountCents <= ledger.heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amountCents`, `refundedCents += amountCents`, append `eventId` |
| `funded` | `freeze` | `amountCents === 0n` | `'frozen'` | Balances unchanged, append `eventId` |
| `frozen` | `unfreeze` | `amountCents === 0n` | `'funded'` | Balances unchanged, append `eventId` |
| `frozen` / `closed` | `release` / `refund` / `freeze` | — | Error | Throws descriptive `Error` |
| `funded` / `closed` | `unfreeze` | — | Error | Throws descriptive `Error` |

---

## 4. Algorithms & Internal Helpers

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new Error(...)` (`REQ-001`).
2. Return a new `EscrowLedger` (`REQ-002`):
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
1. **Idempotency Check (`REQ-004`)**:
   Check `ledger.appliedEventIds.includes(event.eventId)`. If `true`, immediately return `ledger` unchanged regardless of `ledger.state` or `event.amountCents`.
2. **Action Dispatch**:
   Look up `const handler: ActionHandler = ACTION_HANDLERS[event.action];` and return `handler(ledger, event)`.

### 4.3 Shared Disbursement Helper (`applyDisbursement`)
Both `'release'` and `'refund'` share identical state, range validation, `heldCents` decrement, auto-close, and `appliedEventIds` logic. A cohesive helper avoids duplicating this logic:

```ts
function applyDisbursement(
  ledger: EscrowLedger,
  event: EscrowEvent,
  target: 'releasedCents' | 'refundedCents',
): EscrowLedger {
  if (ledger.state !== 'funded') {
    throw new Error(
      `Cannot ${event.action} funds when escrow state is '${ledger.state}'`,
    );
  }
  if (event.amountCents < 1n || event.amountCents > ledger.heldCents) {
    throw new Error(
      `Invalid ${event.action} amount ${event.amountCents}: must be between 1n and ${ledger.heldCents}n`,
    );
  }

  const nextHeldCents: bigint = ledger.heldCents - event.amountCents;
  const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';

  return {
    ...ledger,
    heldCents: nextHeldCents,
    releasedCents:
      target === 'releasedCents'
        ? ledger.releasedCents + event.amountCents
        : ledger.releasedCents,
    refundedCents:
      target === 'refundedCents'
        ? ledger.refundedCents + event.amountCents
        : ledger.refundedCents,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}
```

### 4.4 Shared Freeze/Unfreeze Helper (`applyStateToggle`)
Both `'freeze'` and `'unfreeze'` require `amountCents === 0n` and a specific expected `state` before transitioning to `nextState`:

```ts
function applyStateToggle(
  ledger: EscrowLedger,
  event: EscrowEvent,
  expectedState: EscrowState,
  nextState: EscrowState,
): EscrowLedger {
  if (event.amountCents !== 0n) {
    throw new Error(
      `Invalid ${event.action} amount ${event.amountCents}: must be 0n`,
    );
  }
  if (ledger.state !== expectedState) {
    throw new Error(
      `Cannot ${event.action} escrow when state is '${ledger.state}' (expected '${expectedState}')`,
    );
  }

  return {
    ...ledger,
    state: nextState,
    appliedEventIds: [...ledger.appliedEventIds, event.eventId],
  };
}
```

### 4.5 Action Handler Table (`ACTION_HANDLERS`)

```ts
const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyDisbursement(ledger, event, 'releasedCents'),
  refund: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyDisbursement(ledger, event, 'refundedCents'),
  freeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateToggle(ledger, event, 'funded', 'frozen'),
  unfreeze: (ledger: EscrowLedger, event: EscrowEvent): EscrowLedger =>
    applyStateToggle(ledger, event, 'frozen', 'funded'),
};
```

### 4.6 Conservation Invariant (`REQ-003`)
- `openEscrow`: `principalCents + 0n + 0n === principalCents`, with all components `>= 0n`.
- `release` / `refund`: subtracts `amountCents` from `heldCents` and adds `amountCents` to `releasedCents` or `refundedCents`, preserving the sum `heldCents + releasedCents + refundedCents === principalCents` and ensuring `heldCents >= 0n` because `amountCents <= ledger.heldCents`.
- `freeze` / `unfreeze`: balances are unchanged.

---

## 5. Error-Handling Behavior

All invalid inputs or illegal state transitions throw a standard `Error` with a descriptive message containing the violating action, state, or amount:

| Requirement | Condition | Error Behavior |
| :--- | :--- | :--- |
| `REQ-001` | `openEscrow(principalCents)` with `principalCents <= 0n` | Throws `Error` (e.g., `Principal must be greater than 0n`) |
| `REQ-005` | `freeze` or `unfreeze` with `event.amountCents !== 0n` | Throws `Error` specifying `amountCents` must be `0n` |
| `REQ-007` | `freeze` when `ledger.state !== 'funded'` | Throws `Error` citing current `ledger.state` |
| `REQ-009` | `unfreeze` when `ledger.state !== 'frozen'` | Throws `Error` citing current `ledger.state` |
| `REQ-010` | `release` or `refund` when `ledger.state !== 'funded'` | Throws `Error` citing current `ledger.state` |
| `REQ-011` | `release` or `refund` with `amountCents < 1n` or `amountCents > ledger.heldCents` | Throws `Error` citing valid range `1n..heldCents` |

Note: Idempotency (`REQ-004`) is evaluated **before** action validation, so replaying an already-applied `eventId` never throws even if the ledger has since transitioned to `'frozen'` or `'closed'`.

---

## 6. Verification Plan (`tests/escrow.test.ts`)

Tests use `node:test` (`describe`, `it`) and `node:assert/strict` (`equal`, `deepEqual`, `throws`, `strictEqual`) and cover:
1. Opening an escrow with valid `bigint` principal (`REQ-002`) and rejecting `0n` / negative principals (`REQ-001`).
2. Partial and full `'release'` and `'refund'` flows, verifying exact `bigint` balances, auto-transition to `'closed'` at `heldCents === 0n`, and conservation invariant `heldCents + releasedCents + refundedCents === principalCents` (`REQ-003`, `REQ-012`, `REQ-013`).
3. `'freeze'` and `'unfreeze'` transitions with `0n` amount, blocking `'release'`/`'refund'` while `'frozen'`, and rejecting non-zero amounts or invalid source states (`REQ-005`–`REQ-010`).
4. Out-of-range `'release'`/`'refund'` amounts (`0n`, negative, `> heldCents`) and disbursement attempts on `'closed'` ledgers (`REQ-010`, `REQ-011`).
5. Idempotent replay of an existing `eventId` in `'funded'`, `'frozen'`, and `'closed'` states (`REQ-004`).
6. Immutability: verifying input `ledger` and `ledger.appliedEventIds` remain unmodified after `applyEscrowEvent` returns a new `EscrowLedger` (`REQ-014`).

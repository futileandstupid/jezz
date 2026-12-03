# Design: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Overview

The Escrow Ledger is implemented as a pure, stateless, zero-dependency Node-native TypeScript module in `src/escrow.ts`, verified by a `node:test` suite in `tests/escrow.test.ts`.

### Design Principles
- **Node-native TypeScript (`erasableSyntaxOnly`)**: Uses union types (`EscrowState`, `ActionKind`) and `readonly` interfaces instead of `enum` or parameter properties. All parameters, return values, and internal helpers are explicitly typed with zero `any` usage.
- **Exact Integer Arithmetic**: All monetary quantities use `bigint` cents exclusively (`0n`, `1n`, subtraction, addition, comparisons). No `number` or floating-point conversions occur anywhere in the module.
- **Strict Immutability**: Both `openEscrow` and `applyEscrowEvent` treat inputs as immutable. Every state transition constructs a new `EscrowLedger` object and copies `appliedEventIds` via array spread (`[...ledger.appliedEventIds, event.eventId]`).
- **Table-Driven Dispatch**: Event actions are routed through an exhaustive, typed `Readonly<Record<ActionKind, ActionHandler>>` lookup table rather than `if/else if` or `switch` chains.

### Module Layout

| File | Responsibility |
| --- | --- |
| `src/escrow.ts` | Public domain types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`), action handler lookup table, `openEscrow`, and `applyEscrowEvent`. |
| `tests/escrow.test.ts` | Comprehensive `node:test` + `node:assert/strict` unit test suite covering all EARS requirements, state transitions, invariants, and edge cases. |

---

## 2. Public Types & Function Signatures

Exact exported contract in `src/escrow.ts`:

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

### Internal Types & Helpers

```ts
type ActionHandler = (
  ledger: EscrowLedger,
  event: EscrowEvent,
) => EscrowLedger;

const ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>> = {
  release: handleRelease,
  refund: handleRefund,
  freeze: handleFreeze,
  unfreeze: handleUnfreeze,
};
```

Internal helper functions (module-private):
- `assertPositivePrincipal(principalCents: bigint): void` — enforces `principalCents > 0n`.
- `assertFundedForDisbursement(ledger: EscrowLedger, action: 'release' | 'refund'): void` — enforces `ledger.state === 'funded'`.
- `assertDisbursementAmount(amountCents: bigint, heldCents: bigint, action: 'release' | 'refund'): void` — enforces `1n <= amountCents <= heldCents`.
- `assertZeroControlAmount(amountCents: bigint, action: 'freeze' | 'unfreeze'): void` — enforces `amountCents === 0n`.
- `handleRelease(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
- `handleRefund(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
- `handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
- `handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`

---

## 3. State Machine & Transition Matrix

```text
                 freeze (amount === 0n)
         +------------------------------------+
         |                                    v
     [funded]                             [frozen]
         ^                                    |
         +------------------------------------+
                unfreeze (amount === 0n)
         |
         | release / refund (amount === heldCents)
         v
     [closed]  (terminal for new events; duplicate eventIds remain no-ops)
```

| Current State | Action | Preconditions | Next State | Balance Changes |
| --- | --- | --- | --- | --- |
| Any (`funded` / `frozen` / `closed`) | Any | `event.eventId` already in `ledger.appliedEventIds` | Unchanged | None (returns `ledger` unchanged) |
| `funded` | `release` | `1n <= amountCents < heldCents` | `funded` | `held -= amount`, `released += amount` |
| `funded` | `release` | `amountCents === heldCents` | `closed` | `held = 0n`, `released += amount` |
| `funded` | `refund` | `1n <= amountCents < heldCents` | `funded` | `held -= amount`, `refunded += amount` |
| `funded` | `refund` | `amountCents === heldCents` | `closed` | `held = 0n`, `refunded += amount` |
| `funded` | `freeze` | `amountCents === 0n` | `frozen` | Unchanged |
| `frozen` | `unfreeze` | `amountCents === 0n` | `funded` | Unchanged |
| `frozen` | `release` / `refund` / `freeze` | New `eventId` | Error thrown | None |
| `funded` | `unfreeze` | New `eventId` | Error thrown | None |
| `closed` | `release` / `refund` / `freeze` / `unfreeze` | New `eventId` | Error thrown | None |

---

## 4. Algorithms & Control Flow

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`

1. Validate `principalCents > 0n`.
   - If `principalCents <= 0n`, throw `new RangeError(\`Escrow principalCents must be greater than 0n; received \${principalCents.toString()}n.\`)`.
2. Return a new `EscrowLedger` object:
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

1. **Idempotency Short-Circuit (REQ-2.1)**:
   - Check `if (ledger.appliedEventIds.includes(event.eventId))`.
   - If `true`, immediately return `ledger` unchanged. This executes **before** any state, action, or amount validation so replaying an already-applied `eventId` succeeds in `'funded'`, `'frozen'`, and `'closed'` states without throwing.
2. **Action Handler Lookup (REQ-5.4)**:
   - Verify that `Object.prototype.hasOwnProperty.call(ACTION_HANDLERS, event.action)` is `true` (defensive guard against untyped callers or prototype keys). If not, throw `new Error(\`Unsupported escrow action: \${String(event.action)}.\`)`.
   - Invoke `ACTION_HANDLERS[event.action](ledger, event)` and return the resulting `EscrowLedger`.

### 4.3 `handleRelease` and `handleRefund`

1. **State Guard (REQ-4.1)**:
   - If `ledger.state !== 'funded'`, throw `new Error(\`Cannot apply '\${event.action}' when escrow state is '\${ledger.state}'; expected 'funded'.\`)`.
2. **Amount Bounds Guard (REQ-4.2)**:
   - If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw `new RangeError(\`Invalid '\${event.action}' amount \${event.amountCents.toString()}n; must be between 1n and heldCents (\${ledger.heldCents.toString()}n).\`)`.
3. **Exact Accounting & State Update (REQ-4.3, REQ-4.4, REQ-5.1, REQ-5.2)**:
   - Compute `const nextHeldCents: bigint = ledger.heldCents - event.amountCents;`.
   - Compute `const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';`.
   - For `'release'`, set `releasedCents: ledger.releasedCents + event.amountCents` and preserve `refundedCents: ledger.refundedCents`.
   - For `'refund'`, set `refundedCents: ledger.refundedCents + event.amountCents` and preserve `releasedCents: ledger.releasedCents`.
   - Return a new `EscrowLedger` with `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.

### 4.4 `handleFreeze` and `handleUnfreeze`

1. **Zero-Amount Guard (REQ-3.1)**:
   - If `event.amountCents !== 0n`, throw `new RangeError(\`Action '\${event.action}' requires amountCents === 0n; received \${event.amountCents.toString()}n.\`)`.
2. **State Guard (REQ-3.3, REQ-3.5)**:
   - For `'freeze'`: if `ledger.state !== 'funded'`, throw `new Error(\`Cannot freeze escrow in state '\${ledger.state}'; expected 'funded'.\`)`.
   - For `'unfreeze'`: if `ledger.state !== 'frozen'`, throw `new Error(\`Cannot unfreeze escrow in state '\${ledger.state}'; expected 'frozen'.\`)`.
3. **State Transition (REQ-3.2, REQ-3.4)**:
   - Return a new `EscrowLedger` spreading `ledger`, updating `state` to `'frozen'` (for `'freeze'`) or `'funded'` (for `'unfreeze'`), keeping all cent fields unchanged, and setting `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.

---

## 5. Invariants & Correctness Properties

1. **Strict Cent Conservation (REQ-5.1)**:
   - Base case (`openEscrow`): `principalCents + 0n + 0n === principalCents`.
   - Inductive step (`release`/`refund`): `(heldCents - a) + (releasedCents + a) + refundedCents === heldCents + releasedCents + refundedCents === principalCents` (and symmetrically for `refund`).
   - Inductive step (`freeze`/`unfreeze`/duplicate): cent fields are unchanged.
2. **Non-Negativity**:
   - Because `1n <= event.amountCents <= ledger.heldCents`, `nextHeldCents >= 0n` always holds, and `releasedCents` / `refundedCents` are monotonically non-decreasing.
3. **Closure Biconditional (REQ-5.2)**:
   - `openEscrow` requires `principalCents > 0n`, so initial `heldCents > 0n` and `state === 'funded'`.
   - `freeze` and `unfreeze` preserve `heldCents > 0n` and transition only between `'funded'` and `'frozen'`.
   - `release` and `refund` set `state = nextHeldCents === 0n ? 'closed' : 'funded'`.
   - Once `'closed'`, no new event can modify `heldCents` or `state`.
   - Therefore, `state === 'closed' <=> heldCents === 0n` holds for every reachable `EscrowLedger`.
4. **Immutability (REQ-5.3)**:
   - No property of `ledger` or `event` is mutated; `appliedEventIds` is copied on append.

---

## 6. Error Handling Contract

| Condition | Exception Type | Requirement |
| --- | --- | --- |
| `openEscrow(principalCents)` with `principalCents <= 0n` | `RangeError` | REQ-1.2 |
| `freeze` or `unfreeze` with `amountCents !== 0n` | `RangeError` | REQ-3.1 |
| `freeze` when `state` is `'frozen'` or `'closed'` | `Error` | REQ-3.3 |
| `unfreeze` when `state` is `'funded'` or `'closed'` | `Error` | REQ-3.5 |
| `release` or `refund` when `state` is `'frozen'` or `'closed'` | `Error` | REQ-4.1 |
| `release` or `refund` with `amountCents < 1n` or `amountCents > heldCents` | `RangeError` | REQ-4.2 |
| Unrecognized runtime `action` value | `Error` | Defensive guard |

All thrown errors are instances of `Error` (with `RangeError` subclassing `Error` for numeric domain violations) and carry descriptive messages identifying the failing action, state, or amount.

---

## 7. Verification Strategy (`tests/escrow.test.ts`)

Author unit tests using `node:test` (`describe`, `it`) and `node:assert/strict` covering:
1. **Initialization**: Positive principal (`10_000n`), large `bigint` principal exceeding `Number.MAX_SAFE_INTEGER`, and rejection of `0n` and negative principals (`-1n`, `-500n`).
2. **Disbursements & Auto-Closure**: Partial release, partial refund, mixed release + refund summing to principal (closing escrow at `heldCents === 0n`), full single-step release/refund, and cent conservation assertion (`held + released + refunded === principal`) after every step.
3. **Disbursement Bounds**: Rejection of `0n`, `-1n`, and `heldCents + 1n` for both `release` and `refund`.
4. **Freeze / Unfreeze Lifecycle**: Valid `funded -> frozen -> funded` transitions with `0n`, subsequent disbursements after unfreeze, rejection of non-zero amounts (`1n`, `-1n`), and rejection of invalid state transitions (`freeze` while `frozen`/`closed`, `unfreeze` while `funded`/`closed`, `release`/`refund` while `frozen`/`closed`).
5. **Idempotency**: Replaying an already-applied `eventId` in `'funded'`, `'frozen'`, and `'closed'` states—even with an otherwise-invalid payload (e.g., excessive `amountCents`)—returns the ledger unchanged without throwing.
6. **Immutability**: Verifying original `EscrowLedger` objects and `appliedEventIds` arrays are not mutated after successful or failed `applyEscrowEvent` calls.

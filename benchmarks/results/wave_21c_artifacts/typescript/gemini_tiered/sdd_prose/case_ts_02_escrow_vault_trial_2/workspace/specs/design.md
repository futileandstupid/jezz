# Design Document: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Layout

This design implements the immutable, exact-integer (`bigint`) escrow ledger defined in `spec.md` using Node-native TypeScript (`erasableSyntaxOnly`) with zero external runtime dependencies.

### 1.1 File Structure

| File Path | Responsibility |
| --- | --- |
| `src/escrow.ts` | Public types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`), pure state-transition functions (`openEscrow`, `applyEscrowEvent`), and internal lookup-table action handlers. |
| `tests/escrow.test.ts` | Verification suite using `node:test` and `node:assert/strict` covering REQ-001 through REQ-017, all acceptance scenarios, immutability, and conservation invariants. |

### 1.2 TypeScript (`erasableSyntaxOnly`) Constraints

- Use string literal union types (`EscrowState`, `ActionKind`) instead of TypeScript `enum` declarations.
- Use `interface` declarations with `readonly` properties and `readonly string[]` arrays; avoid parameter properties and namespaces.
- Annotate every function parameter, helper, and return type explicitly with zero usage of `any`.
- Use explicit `.ts` relative specifiers in test imports (e.g., `import { openEscrow, applyEscrowEvent } from '../src/escrow.ts';`) for native Node TypeScript execution.

---

## 2. Public API Definitions

All exported types and function signatures in `src/escrow.ts` match `spec.md` verbatim:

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

### 2.1 Internal Types

```ts
type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;

type DisbursementKind = 'release' | 'refund';
```

---

## 3. State Machine & Transition Matrix

### 3.1 States

- `'funded'`: Active escrow holding `heldCents > 0n`. Accepts `release`, `refund`, and `freeze`.
- `'frozen'`: Disputed escrow holding `heldCents > 0n`. Accepts only `unfreeze`; rejects `release`, `refund`, and `freeze`.
- `'closed'`: Terminal state with `heldCents === 0n`. Rejects all new (unseen) events.

### 3.2 Transition Table (for unseen `eventId`)

| Current State | Action | Amount Precondition | Next State | Balance Effect |
| --- | --- | --- | --- | --- |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amountCents`, `releasedCents += amountCents` |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amountCents`, `refundedCents += amountCents` |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` | Balances unchanged |
| `'funded'` | `'unfreeze'` | — | **Throw Error** | N/A |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` | Balances unchanged |
| `'frozen'` | `'freeze'` / `'release'` / `'refund'` | — | **Throw Error** | N/A |
| `'closed'` | Any action | — | **Throw Error** | N/A |

### 3.3 Idempotency Precedence

When `event.eventId` is already present in `ledger.appliedEventIds`, `applyEscrowEvent` short-circuits immediately after validating `eventId` is non-empty and returns the input `ledger` reference unchanged—regardless of `ledger.state` (`'funded'`, `'frozen'`, or `'closed'`) or `event.action`/`event.amountCents` (REQ-003).

---

## 4. Algorithms & Control Flow

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`

1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new RangeError(\`Escrow principalCents must be greater than 0n, received ${principalCents.toString()}n\`)` (REQ-002).
2. Construct and return an immutable `EscrowLedger` (REQ-001):
   - `principalCents`
   - `heldCents: principalCents`
   - `releasedCents: 0n`
   - `refundedCents: 0n`
   - `state: 'funded'`
   - `appliedEventIds: Object.freeze([] as readonly string[])`
3. Freeze the returned ledger object with `Object.freeze(...)` to enforce runtime immutability alongside TypeScript `readonly` types.

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`

1. **Event ID validation (REQ-004)**:
   - If `event.eventId.trim().length === 0`, throw `new Error('Escrow eventId must be a non-empty, non-whitespace string')`.
2. **Idempotency check (REQ-003)**:
   - If `ledger.appliedEventIds.includes(event.eventId)`, return `ledger` unchanged.
3. **Lookup-table dispatch (Article VI)**:
   - Look up `const handler: ActionHandler | undefined = ACTION_HANDLERS[event.action]`, where `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` maps:
     - `'freeze'` -> `handleFreeze`
     - `'unfreeze'` -> `handleUnfreeze`
     - `'release'` -> `(l, e) => handleDisbursement(l, e, 'release')`
     - `'refund'` -> `(l, e) => handleDisbursement(l, e, 'refund')`
   - If `handler === undefined` (defensive guard for untyped runtime callers), throw `new Error(\`Unsupported escrow action: ${String(event.action)}\`)`.
4. Invoke `return handler(ledger, event)`.

### 4.3 Internal Action Handlers

#### `handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. If `event.amountCents !== 0n`, throw `new RangeError(\`Freeze action requires amountCents === 0n, received ${event.amountCents.toString()}n\`)` (REQ-005).
2. If `ledger.state !== 'funded'`, throw `new Error(\`Cannot freeze escrow in '${ledger.state}' state; expected 'funded'\`)` (REQ-008).
3. Return a frozen new `EscrowLedger` with `...ledger`, `state: 'frozen'`, and `appliedEventIds: Object.freeze([...ledger.appliedEventIds, event.eventId])` (REQ-007, REQ-016).

#### `handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. If `event.amountCents !== 0n`, throw `new RangeError(\`Unfreeze action requires amountCents === 0n, received ${event.amountCents.toString()}n\`)` (REQ-006).
2. If `ledger.state !== 'frozen'`, throw `new Error(\`Cannot unfreeze escrow in '${ledger.state}' state; expected 'frozen'\`)` (REQ-010).
3. Return a frozen new `EscrowLedger` with `...ledger`, `state: 'funded'`, and `appliedEventIds: Object.freeze([...ledger.appliedEventIds, event.eventId])` (REQ-009, REQ-016).

#### `handleDisbursement(ledger: EscrowLedger, event: EscrowEvent, kind: DisbursementKind): EscrowLedger`
1. If `ledger.state !== 'funded'`, throw `new Error(\`Cannot ${kind} funds while escrow is in '${ledger.state}' state; expected 'funded'\`)` (REQ-011).
2. If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw `new RangeError(\`${kind} amountCents must be between 1n and ${ledger.heldCents.toString()}n, received ${event.amountCents.toString()}n\`)` (REQ-012).
3. Compute exact `bigint` balances:
   - `const nextHeldCents: bigint = ledger.heldCents - event.amountCents;`
   - `const nextReleasedCents: bigint = kind === 'release' ? ledger.releasedCents + event.amountCents : ledger.releasedCents;`
   - `const nextRefundedCents: bigint = kind === 'refund' ? ledger.refundedCents + event.amountCents : ledger.refundedCents;`
   - `const nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded';`
4. Assert conservation invariant (REQ-015): `nextHeldCents + nextReleasedCents + nextRefundedCents === ledger.principalCents` (guaranteed algebraically since subtracting `amountCents` from `heldCents` and adding `amountCents` to either `releasedCents` or `refundedCents` leaves the sum invariant; validated defensively before returning).
5. Return a frozen new `EscrowLedger` with updated balances, `state: nextState`, and `appliedEventIds: Object.freeze([...ledger.appliedEventIds, event.eventId])` (REQ-013, REQ-014, REQ-016).

---

## 5. Error Handling Behavior

All error paths throw descriptive `Error` or `RangeError` (a subclass of `Error`) instances without mutating state or swallowing failures:

| Condition | Requirement | Exception Type | Behavior |
| --- | --- | --- | --- |
| `openEscrow(principalCents <= 0n)` | REQ-002 | `RangeError` | Rejects `0n` and negative principals. |
| Empty or whitespace-only `event.eventId` | REQ-004 | `Error` | Checked first in `applyEscrowEvent`. |
| Duplicate `event.eventId` in `appliedEventIds` | REQ-003 | *(None)* | Returns `ledger` unchanged in any state. |
| `freeze` / `unfreeze` with `amountCents !== 0n` | REQ-005, REQ-006 | `RangeError` | Rejects positive or negative non-zero amounts. |
| `freeze` when state is `'frozen'` or `'closed'` | REQ-008 | `Error` | Rejects invalid state transition. |
| `unfreeze` when state is `'funded'` or `'closed'` | REQ-010 | `Error` | Rejects invalid state transition. |
| `release` / `refund` when state is `'frozen'` or `'closed'` | REQ-011 | `Error` | Rejects disbursements outside `'funded'` state. |
| `release` / `refund` with `amountCents < 1n` or `> heldCents` | REQ-012 | `RangeError` | Rejects zero, negative, or over-withdrawal amounts. |
| Unknown runtime `action` value | Defensive | `Error` | Rejects unrecognized action kinds safely. |

---

## 6. Invariants, Exact Arithmetic, & Immutability

1. **Exact Integer Arithmetic (Article III / REQ-015)**: All monetary quantities use `bigint` (`0n`, `1n`, subtraction, addition). No `number` or floating-point conversions occur anywhere in the module, ensuring exact cent conservation even beyond `Number.MAX_SAFE_INTEGER`.
2. **Conservation Invariant**:
   - Base case (`openEscrow`): `principalCents + 0n + 0n === principalCents`.
   - Freeze / Unfreeze: balances are unchanged, so sum remains `principalCents`.
   - Release / Refund: `(held - a) + (released + a) + refunded === held + released + refunded === principalCents` (and symmetrically for `refund`).
3. **Immutability (REQ-016)**:
   - Input `ledger` and `ledger.appliedEventIds` are never mutated.
   - Every state transition allocates a fresh ledger object and a fresh `appliedEventIds` array (`[...ledger.appliedEventIds, event.eventId]`), both frozen via `Object.freeze`.
   - On duplicate `eventId`, the original `ledger` object reference is returned directly (`assert.strictEqual(result, ledger)`).

---

## 7. Verification Plan (`tests/escrow.test.ts`)

Tests are authored with `node:test` (`describe`, `it`) and `node:assert/strict`, executable directly via `node --test tests/escrow.test.ts`:

| Test Case | Requirements Covered |
| --- | --- |
| `openEscrow` initializes valid positive `bigint` principal (including values > `Number.MAX_SAFE_INTEGER`) | REQ-001, REQ-015, REQ-017 |
| `openEscrow` throws on `0n` and negative `bigint` values | REQ-002 |
| Partial `release` updates `heldCents` and `releasedCents`, stays `'funded'`, conserves principal | REQ-013, REQ-015 |
| Partial `refund` updates `heldCents` and `refundedCents`, stays `'funded'`, conserves principal | REQ-014, REQ-015 |
| Mixed `release` + final `refund` (and full single `release`) transitions to `'closed'` when `heldCents === 0n` | REQ-013, REQ-014, REQ-015 |
| `freeze` on `'funded'` transitions to `'frozen'`; `unfreeze` on `'frozen'` returns to `'funded'` | REQ-007, REQ-009 |
| `freeze` and `unfreeze` reject non-zero `amountCents` (`1n`, `-1n`) | REQ-005, REQ-006 |
| `freeze` rejected in `'frozen'` and `'closed'`; `unfreeze` rejected in `'funded'` and `'closed'` | REQ-008, REQ-010 |
| `release` and `refund` rejected in `'frozen'` and `'closed'` states | REQ-011 |
| `release` and `refund` rejected for `0n`, negative amounts, and `heldCents + 1n` | REQ-012 |
| Empty and whitespace-only `eventId` throws | REQ-004 |
| Duplicate `eventId` returns exact same `ledger` unchanged in `'funded'`, `'frozen'`, and `'closed'` states | REQ-003 |
| Input `ledger` and `appliedEventIds` remain completely unmutated across all transitions | REQ-016 |

# design.md
# Escrow Ledger Architectural Design (`src/escrow.ts`)

## 1. Architecture & Module Layout

The escrow ledger is implemented as a pure, deterministic, side-effect-free TypeScript module targeting Node-native TypeScript (`erasableSyntaxOnly`, no `enum` or parameter properties, explicit `readonly` types, no `any`).

- **`src/escrow.ts`**: Exports the domain types (`EscrowState`, `ActionKind`, `EscrowEvent`, `EscrowLedger`) and pure state-transition functions (`openEscrow`, `applyEscrowEvent`), backed by cohesive internal validation and transition helpers.
- **`tests/escrow.test.ts`**: `node:test` and `node:assert/strict` verification suite covering initialization, idempotency, freeze/unfreeze lifecycle, partial/full release and refund, principal conservation, immutability, and error cases.

### Design Principles
- **Immutability**: Neither `openEscrow` nor `applyEscrowEvent` mutates input objects or arrays. `appliedEventIds` is cloned via `[...ledger.appliedEventIds, event.eventId]` on every non-idempotent transition.
- **Exact Integer Arithmetic**: All monetary quantities use `bigint` cents (`0n`, `1n`, etc.). No floating-point numbers are used anywhere, guaranteeing exact conservation: `heldCents + releasedCents + refundedCents === principalCents`.
- **Table-Driven Dispatch**: Action transitions in `applyEscrowEvent` are dispatched via a typed `Record<ActionKind, ActionHandler>` lookup table rather than a long `if/else` chain, keeping each action's validation and transition logic isolated and cohesive.

---

## 2. Public API & Exact Type Definitions

All public symbols in `src/escrow.ts` match `spec.md` verbatim:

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

## 3. State Machine & Transition Matrix

```text
               freeze (0n) 
  [funded] ------------------> [frozen]
     ^                            |
     |       unfreeze (0n)        |
     +----------------------------+
     |
     | release(1n..heldCents) or refund(1n..heldCents)
     |
     +--> if newHeldCents > 0n  --> [funded]
     +--> if newHeldCents === 0n -> [closed] (terminal for new events)
```

| Current `state` | `action` | `amountCents` Constraint | Next `state` | Balance Delta |
| --- | --- | --- | --- | --- |
| `'funded'` | `'release'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amount`, `releasedCents += amount` |
| `'funded'` | `'refund'` | `1n <= amountCents <= heldCents` | `'closed'` if `heldCents - amountCents === 0n`, else `'funded'` | `heldCents -= amount`, `refundedCents += amount` |
| `'funded'` | `'freeze'` | `amountCents === 0n` | `'frozen'` | Unchanged |
| `'frozen'` | `'unfreeze'` | `amountCents === 0n` | `'funded'` | Unchanged |
| Any | Duplicate `eventId` | Any (ignored) | Unchanged (returns `ledger`) | Unchanged |
| Any other combination | — | — | Throws `Error` / `RangeError` | No mutation |

---

## 4. Algorithms & Control Flow

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw `new RangeError(\`principalCents must be positive, received ${principalCents}\`)` (REQ-1).
2. Return a new `EscrowLedger` object (REQ-2):
   - `principalCents`
   - `heldCents: principalCents`
   - `releasedCents: 0n`
   - `refundedCents: 0n`
   - `state: 'funded'`
   - `appliedEventIds: []`

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`
1. **Idempotency Short-Circuit (REQ-3)**:
   - Check `ledger.appliedEventIds.includes(event.eventId)` before any state or amount validation.
   - If `true`, return `ledger` directly (preserving reference and exact contents in `'funded'`, `'frozen'`, and `'closed'` states).
2. **Action Lookup & Dispatch**:
   - Look up `ACTION_HANDLERS[event.action]` in a `Record<ActionKind, ActionHandler>` map.
   - If the action handler is missing (defensive runtime guard), throw `new Error(\`Unsupported escrow action: ${String(event.action)}\`)`.
   - Delegate to the handler and return the resulting `EscrowLedger`.

### 4.3 Cohesive Internal Helpers

- **`applyFreeze(ledger, event)`** (REQ-4, REQ-5, REQ-6):
  1. If `event.amountCents !== 0n`, throw `RangeError`.
  2. If `ledger.state !== 'funded'`, throw `Error` (cannot freeze `'frozen'` or `'closed'` ledger).
  3. Return `{ ...ledger, state: 'frozen', appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

- **`applyUnfreeze(ledger, event)`** (REQ-4, REQ-7, REQ-8):
  1. If `event.amountCents !== 0n`, throw `RangeError`.
  2. If `ledger.state !== 'frozen'`, throw `Error` (cannot unfreeze `'funded'` or `'closed'` ledger).
  3. Return `{ ...ledger, state: 'funded', appliedEventIds: [...ledger.appliedEventIds, event.eventId] }`.

- **`applyDisbursement(ledger, event, target: 'releasedCents' | 'refundedCents')`** (REQ-9, REQ-10, REQ-11, REQ-12, REQ-13):
  - Shared helper parameterized by target field (`'releasedCents'` for `'release'`, `'refundedCents'` for `'refund'`) to avoid duplicating validation and conservation logic:
  1. If `ledger.state !== 'funded'`, throw `Error` (disbursements blocked in `'frozen'` or `'closed'`).
  2. If `event.amountCents < 1n || event.amountCents > ledger.heldCents`, throw `RangeError`.
  3. Compute `nextHeldCents = ledger.heldCents - event.amountCents`.
  4. Compute `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`.
  5. Return a new `EscrowLedger` with `heldCents: nextHeldCents`, the incremented `releasedCents` or `refundedCents`, `state: nextState`, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.

### 4.4 Conservation Invariant (REQ-13)
- `openEscrow` initializes `heldCents = principalCents`, `releasedCents = 0n`, `refundedCents = 0n`, so `heldCents + releasedCents + refundedCents === principalCents` holds at creation.
- `applyFreeze` and `applyUnfreeze` leave all cent fields unchanged.
- `applyDisbursement` subtracts `event.amountCents` from `heldCents` and adds the exact same `event.amountCents` to either `releasedCents` or `refundedCents`. By induction, `heldCents + releasedCents + refundedCents === principalCents` holds for every reachable `EscrowLedger`.

---

## 5. Error-Handling Behavior

All invalid operations throw descriptive `RangeError` (for out-of-domain numeric/cent amounts) or `Error` (for invalid state transitions) without mutating `ledger`:

| Condition | Exception Type | Requirement |
| --- | --- | --- |
| `openEscrow(principalCents)` with `principalCents <= 0n` | `RangeError` | REQ-1 |
| `'freeze'` or `'unfreeze'` with `amountCents !== 0n` | `RangeError` | REQ-4 |
| `'freeze'` when `state` is `'frozen'` or `'closed'` | `Error` | REQ-6 |
| `'unfreeze'` when `state` is `'funded'` or `'closed'` | `Error` | REQ-8 |
| `'release'` or `'refund'` when `state` is `'frozen'` or `'closed'` | `Error` | REQ-9 |
| `'release'` or `'refund'` with `amountCents < 1n` or `amountCents > ledger.heldCents` | `RangeError` | REQ-10 |

---

## 6. Verification Plan (`tests/escrow.test.ts`)

Using `node:test` (`describe`, `it`) and `node:assert/strict`:
1. **Initialization (REQ-1, REQ-2)**: Valid positive `bigint` principal sets `heldCents === principalCents`, zero released/refunded, `state === 'funded'`, `appliedEventIds === []`; `0n` and negative principals throw.
2. **Idempotency (REQ-3)**: Replaying an existing `eventId` in `'funded'`, `'frozen'`, and `'closed'` states returns the exact `ledger` unchanged, even if action/amount differ.
3. **Freeze / Unfreeze (REQ-4..REQ-8)**: Freeze from `'funded'` -> `'frozen'`; unfreeze from `'frozen'` -> `'funded'`; non-zero amounts throw; double-freeze, unfreeze-when-funded, and freeze/unfreeze-when-closed throw.
4. **Release / Refund & Auto-Close (REQ-9..REQ-13)**: Partial release + partial refund sequences preserve `heldCents + releasedCents + refundedCents === principalCents`, transition to `'closed'` iff `heldCents === 0n`, reject `amountCents < 1n` or `amountCents > heldCents`, and reject disbursements while `'frozen'` or `'closed'`.
5. **Immutability**: Verify prior `EscrowLedger` snapshots and their `appliedEventIds` arrays remain unmodified after subsequent `applyEscrowEvent` calls.

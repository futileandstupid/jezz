# design.md
# Design: Escrow Ledger (`src/escrow.ts`)

## 1. Architecture & Module Layout

The escrow ledger is implemented as a self-contained, zero-dependency, pure-functional TypeScript module compatible with Node-native TypeScript execution (`erasableSyntaxOnly`).

- **Implementation Module**: `src/escrow.ts`
  - Exports only erasable TypeScript constructs (`type`, `interface`, `function`, `const`).
  - Uses `bigint` exclusively for all monetary cent quantities to guarantee exact integer arithmetic and strict conservation of principal.
  - Enforces immutability via `readonly` interface properties and `readonly string[]` arrays, returning fresh object and array instances on every state-mutating transition.
- **Verification Suite**: `tests/escrow.test.ts`
  - Uses Node's built-in `node:test` (`describe`, `it`) and `node:assert/strict`.
  - Imports directly from `../src/escrow.ts` (or `./escrow.ts` per project `tsconfig.json` / Node native TS resolution).

---

## 2. Public Types & Function Signatures

All public symbols, field names, and signatures in `src/escrow.ts` match `spec.md` verbatim:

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

## 3. State Machine & Transition Matrix

The escrow ledger models a deterministic finite state machine with three states (`funded`, `frozen`, `closed`) and four actions (`release`, `refund`, `freeze`, `unfreeze`).

| Current State | Action | Amount Constraint | Next State | Balance Effect | Error Condition |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Any (`funded`, `frozen`, `closed`) | Any (duplicate `eventId`) | Ignored (idempotent) | Unchanged | Unchanged | None (returns `ledger` as-is) |
| `funded` | `release` | `1n <= amountCents < heldCents` | `funded` | `heldCents -= amountCents`, `releasedCents += amountCents` | Throws if `< 1n` or `> heldCents` |
| `funded` | `release` | `amountCents === heldCents` | `closed` | `heldCents = 0n`, `releasedCents += amountCents` | Throws if `< 1n` or `> heldCents` |
| `funded` | `refund` | `1n <= amountCents < heldCents` | `funded` | `heldCents -= amountCents`, `refundedCents += amountCents` | Throws if `< 1n` or `> heldCents` |
| `funded` | `refund` | `amountCents === heldCents` | `closed` | `heldCents = 0n`, `refundedCents += amountCents` | Throws if `< 1n` or `> heldCents` |
| `funded` | `freeze` | `amountCents === 0n` | `frozen` | Unchanged | Throws if `amountCents !== 0n` |
| `frozen` | `unfreeze` | `amountCents === 0n` | `funded` | Unchanged | Throws if `amountCents !== 0n` |
| `frozen` | `release`, `refund`, `freeze` | N/A | N/A | N/A | Throws `Error` (invalid state) |
| `closed` | `release`, `refund`, `freeze`, `unfreeze` | N/A | N/A | N/A | Throws `Error` (escrow closed) |
| `funded` | `unfreeze` | N/A | N/A | N/A | Throws `Error` (not frozen) |

---

## 4. Core Algorithms & Internal Structure

### 4.1 `openEscrow(principalCents: bigint): EscrowLedger`
1. Validate `principalCents > 0n`. If `principalCents <= 0n`, throw a `RangeError` with a descriptive message (REQ-1.2).
2. Return a newly constructed `EscrowLedger` (REQ-1.1):
   - `principalCents`
   - `heldCents: principalCents`
   - `releasedCents: 0n`
   - `refundedCents: 0n`
   - `state: 'funded'`
   - `appliedEventIds: []`

### 4.2 `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger`

1. **Idempotency Gate (REQ-2.1)**:
   - Check `ledger.appliedEventIds.includes(event.eventId)` **before** any state or amount validation.
   - If `true`, return `ledger` directly (preserving reference identity and avoiding any allocation or error).
2. **Action Dispatch via Lookup Table**:
   - Define an internal `ActionHandler` type:
     ```ts
     type ActionHandler = (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger;
     ```
   - Map each `ActionKind` in a `Record<ActionKind, ActionHandler>` lookup table (`ACTION_HANDLERS`) rather than an `if/else` chain:
     - `'release'` -> `applyDisbursement(ledger, event, 'release')`
     - `'refund'` -> `applyDisbursement(ledger, event, 'refund')`
     - `'freeze'` -> `applyFreeze(ledger, event)`
     - `'unfreeze'` -> `applyUnfreeze(ledger, event)`
   - If `event.action` is not present on `ACTION_HANDLERS` (defensive runtime check), throw an `Error`.
3. **Shared Disbursement Helper (`applyDisbursement`)**:
   - Unifies `release` and `refund` logic (REQ-4.1 through REQ-4.4) without duplicating validation or state-closing logic:
     1. Assert `ledger.state === 'funded'`; otherwise throw `Error` describing the invalid state (`frozen` or `closed`).
     2. Assert `event.amountCents >= 1n && event.amountCents <= ledger.heldCents`; otherwise throw `RangeError` describing the out-of-bounds amount.
     3. Compute `nextHeldCents = ledger.heldCents - event.amountCents`.
     4. Compute `nextState: EscrowState = nextHeldCents === 0n ? 'closed' : 'funded'`.
     5. Return a new `EscrowLedger` spreading `ledger`, updating `heldCents: nextHeldCents`, incrementing either `releasedCents` (for `'release'`) or `refundedCents` (for `'refund'`), setting `state: nextState`, and setting `appliedEventIds: [...ledger.appliedEventIds, event.eventId]`.
4. **Freeze & Unfreeze Helpers (`applyFreeze`, `applyUnfreeze`)**:
   - Can share a small state-transition helper `applyStateToggle(ledger, event, expectedState, nextState)`:
     1. Assert `event.amountCents === 0n`; otherwise throw `RangeError` (REQ-3.1).
     2. Assert `ledger.state === expectedState`; otherwise throw `Error` (REQ-3.3, REQ-3.5).
     3. Return a new `EscrowLedger` with `...ledger`, `state: nextState`, and `appliedEventIds: [...ledger.appliedEventIds, event.eventId]` (REQ-3.2, REQ-3.4).

### 4.3 Principal Conservation & Immutability Invariants
- **Conservation (REQ-5.1)**:
  - Initial state: `heldCents (P) + releasedCents (0n) + refundedCents (0n) === P`.
  - `release` of `A`: `(heldCents - A) + (releasedCents + A) + refundedCents === P`.
  - `refund` of `A`: `(heldCents - A) + releasedCents + (refundedCents + A) === P`.
  - `freeze` / `unfreeze`: balances unchanged, sum remains `P`.
- **Immutability (REQ-5.2)**:
  - Input `ledger` is never mutated; `appliedEventIds` is copied via `[...ledger.appliedEventIds, event.eventId]`.

---

## 5. Error-Handling Behavior

All invalid inputs and disallowed transitions throw descriptive `Error` or `RangeError` instances immediately without mutating inputs or swallowing exceptions:

| Condition | Exception Type | Requirement |
| :--- | :--- | :--- |
| `openEscrow(principalCents)` with `principalCents <= 0n` | `RangeError` | REQ-1.2 |
| `freeze` or `unfreeze` with `amountCents !== 0n` | `RangeError` | REQ-3.1 |
| `freeze` when `ledger.state !== 'funded'` | `Error` | REQ-3.3 |
| `unfreeze` when `ledger.state !== 'frozen'` | `Error` | REQ-3.5 |
| `release` or `refund` when `ledger.state !== 'funded'` | `Error` | REQ-4.1 |
| `release` or `refund` with `amountCents < 1n` or `amountCents > ledger.heldCents` | `RangeError` | REQ-4.2 |
| Unknown `action` at runtime | `Error` | Defensive guard |

---

## 6. Verification Strategy (`tests/escrow.test.ts`)

The `node:test` suite at `tests/escrow.test.ts` will verify:
1. **Opening (`REQ-1`)**: Positive principal initialization (`10_000n`), rejection of `0n` and negative principals (`-500n`).
2. **Disbursements (`REQ-4`, `REQ-5`)**: Partial `release`, partial `refund`, full `release` closing escrow, full `refund` closing escrow, mixed partial `release` + remaining `refund` closing escrow, and invariant check `heldCents + releasedCents + refundedCents === principalCents` after every step.
3. **Freeze/Unfreeze (`REQ-3`)**: `freeze` from `funded` with `0n`, blocking `release`/`refund`/`freeze` while `frozen`, `unfreeze` back to `funded`, allowing disbursements after `unfreeze`, rejecting non-zero `amountCents` on `freeze`/`unfreeze`, and rejecting `freeze`/`unfreeze` on `closed` ledgers.
4. **Idempotency (`REQ-2`)**: Re-applying a previously applied `eventId` in `funded`, `frozen`, and `closed` states returns the exact `ledger` unchanged (including when replaying a `release` on a now-`frozen` or `closed` ledger).
5. **Immutability (`REQ-5.2`)**: Original `ledger` fields and `appliedEventIds` array remain unmodified after both valid transitions and thrown errors.
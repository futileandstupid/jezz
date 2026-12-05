# Tasks: Escrow Ledger State Machine (`src/escrow.ts`)

## 1. Public Types & Module Scaffolding (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` targeting Node-native TypeScript (`erasableSyntaxOnly`) with explicit parameter/return type annotations, `readonly` data structures, and no `any` (`REQ-INV-04`).
- [x] 1.2 Export union types `EscrowState` (`'funded' | 'frozen' | 'closed'`) and `ActionKind` (`'release' | 'refund' | 'freeze' | 'unfreeze'`), along with `readonly` interfaces `EscrowEvent` and `EscrowLedger` matching `spec.md` verbatim.

## 2. Escrow Opening (`openEscrow`)

- [x] 2.1 Implement and export `openEscrow(principalCents: bigint): EscrowLedger` validating `principalCents > 0n` and throwing a descriptive `Error` when `principalCents <= 0n` (`REQ-OPEN-02`).
- [x] 2.2 Return a newly allocated `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []` (`REQ-OPEN-01`, `REQ-INV-01`).

## 3. Action-Dispatch Lookup Table & Event Handlers (`applyEscrowEvent`)

- [x] 3.1 Implement internal helper `assertDisbursementAllowed(ledger: EscrowLedger, event: EscrowEvent): void` verifying `ledger.state === 'funded'` and `1n <= event.amountCents <= ledger.heldCents`, throwing descriptive `Error`s on violations (`REQ-REL-01`, `REQ-REL-02`, `REQ-REF-01`, `REQ-REF-02`).
- [x] 3.2 Implement `handleRelease` and `handleRefund` pure handlers returning freshly allocated `EscrowLedger` objects with exact `bigint` balance updates, setting `state` to `'closed'` iff `nextHeldCents === 0n`, and appending `event.eventId` to a new `appliedEventIds` array (`REQ-REL-03`, `REQ-REF-03`, `REQ-INV-01`, `REQ-INV-02`, `REQ-INV-03`).
- [x] 3.3 Implement `handleFreeze` and `handleUnfreeze` pure handlers enforcing `event.amountCents === 0n` and valid source states (`'funded'` for `'freeze'`, `'frozen'` for `'unfreeze'`), throwing descriptive `Error`s otherwise, and returning new `EscrowLedger` instances with unchanged balances and appended `eventId` (`REQ-FRZ-01`, `REQ-FRZ-02`, `REQ-FRZ-03`, `REQ-UNFRZ-01`, `REQ-UNFRZ-02`, `REQ-UNFRZ-03`, `REQ-INV-03`).
- [x] 3.4 Define `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` mapping `'release'`, `'refund'`, `'freeze'`, and `'unfreeze'` to their handlers without a long `if/else if` chain (`REQ-INV-04`).
- [x] 3.5 Implement and export `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` to: (a) return `ledger` unchanged if `ledger.appliedEventIds.includes(event.eventId)` in any state (`REQ-IDEM-01`), (b) reject empty or whitespace-only `eventId` (`REQ-VAL-01`), (c) verify `Object.hasOwn(ACTION_HANDLERS, event.action)` and throw on unknown/prototype-key actions (`REQ-VAL-02`), and (d) dispatch to `ACTION_HANDLERS[event.action](ledger, event)`.

## 4. Unit Testing (`tests/escrow.test.ts`)

- [x] 4.1 Create `tests/escrow.test.ts` using `node:test` and `node:assert/strict` with tests for `openEscrow` covering positive principals (`1n`, typical values, and `bigint` > `Number.MAX_SAFE_INTEGER`) and rejection of `0n` and negative principals.
- [x] 4.2 Add unit tests for `release` and `refund` transitions: partial release, partial refund, mixed partial release followed by final refund closing the ledger, full single release closing the ledger, full single refund closing the ledger, and asserting `heldCents + releasedCents + refundedCents === principalCents` after every step.
- [x] 4.3 Add unit tests for `freeze` and `unfreeze` lifecycle (`'funded' -> 'frozen' -> 'funded'`, then disbursement to `'closed'`), rejecting non-zero amounts (`1n`, `-1n`), and rejecting invalid source states (`'frozen'` freeze, `'funded'` unfreeze, `'closed'` freeze/unfreeze).
- [x] 4.4 Add unit tests for disbursement guards rejecting `release` and `refund` when `'frozen'` or `'closed'`, and rejecting `0n`, negative, or `> heldCents` amounts.
- [x] 4.5 Add unit tests for idempotent event replay confirming duplicate `eventId` returns `ledger` unchanged in `'funded'`, `'frozen'`, and `'closed'` states without throwing or duplicating `eventId`.
- [x] 4.6 Add unit tests for input validation and immutability: empty/whitespace `eventId` rejection, runtime unknown/prototype-key action (e.g., `'toString'`) rejection, and verifying the input `ledger` and its `appliedEventIds` array are never mutated on successful or failing calls.

## 5. Verification & Completion

- [x] 5.1 Execute `node --test tests/escrow.test.ts` and verify all unit tests pass under Node-native TypeScript execution.
- [x] 5.2 Confirm strict TypeScript compliance (`erasableSyntaxOnly`, no `any`, explicit annotations, `readonly` interfaces) and mark all checklist items in `tasks.md` as completed (`- [x]`).

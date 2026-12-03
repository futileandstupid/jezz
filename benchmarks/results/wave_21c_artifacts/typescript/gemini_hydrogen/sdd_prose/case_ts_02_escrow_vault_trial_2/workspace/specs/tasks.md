# tasks.md
# Escrow Ledger Implementation Tasks

## Phase 1: Module Types & Public API Scaffolding (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` using Node-native TypeScript (`erasableSyntaxOnly` compatible: no `enum`, `namespace`, or parameter properties) and zero `any` usage.
- [x] 1.2 Define and export `EscrowState` (`'funded' | 'frozen' | 'closed'`) and `ActionKind` (`'release' | 'refund' | 'freeze' | 'unfreeze'`).
- [x] 1.3 Define and export `readonly` interfaces `EscrowEvent` (`eventId: string`, `action: ActionKind`, `amountCents: bigint`) and `EscrowLedger` (`principalCents: bigint`, `heldCents: bigint`, `releasedCents: bigint`, `refundedCents: bigint`, `state: EscrowState`, `appliedEventIds: readonly string[]`).

## Phase 2: Ledger Initialization & State Transition Logic (`src/escrow.ts`)

- [x] 2.1 Implement and export `openEscrow(principalCents: bigint): EscrowLedger`, throwing a descriptive `Error` when `principalCents <= 0n` and otherwise returning an initialized `'funded'` `EscrowLedger` with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []`.
- [x] 2.2 Implement internal helper `applyStateToggle(ledger: EscrowLedger, event: EscrowEvent, expectedState: EscrowState, nextState: EscrowState): EscrowLedger` to validate `ledger.state === expectedState` and `event.amountCents === 0n`, returning a new immutable `EscrowLedger` with updated `state` and appended `event.eventId`.
- [x] 2.3 Implement internal helper `applyDisbursement(ledger: EscrowLedger, event: EscrowEvent, targetField: 'releasedCents' | 'refundedCents'): EscrowLedger` to validate `ledger.state === 'funded'` and `1n <= event.amountCents <= ledger.heldCents`, subtract `event.amountCents` from `heldCents`, add it to `targetField`, transition `state` to `'closed'` iff `nextHeldCents === 0n` (otherwise `'funded'`), and return a new immutable `EscrowLedger` with appended `event.eventId`.
- [x] 2.4 Define the table-driven `ACTION_HANDLERS: Record<ActionKind, (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger>` mapping `'freeze'`, `'unfreeze'`, `'release'`, and `'refund'` to `applyStateToggle` and `applyDisbursement`.
- [x] 2.5 Implement and export `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` to reject empty `event.eventId` (`length === 0`) with an `Error`, return `ledger` unchanged if `ledger.appliedEventIds.includes(event.eventId)` (idempotent replay in any state), and otherwise dispatch via `ACTION_HANDLERS[event.action]`.

## Phase 3: Unit & Scenario Test Suite (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` importing `openEscrow`, `applyEscrowEvent`, and relevant types from `../src/escrow.ts`.
- [x] 3.2 Add tests for `openEscrow`: positive `principalCents` initialization (`heldCents === principalCents`, `0n` released/refunded, `state: 'funded'`, `appliedEventIds: []`) and `Error` thrown for `0n` and negative `principalCents`.
- [x] 3.3 Add tests for partial and full `'release'` and `'refund'` events: verify exact `bigint` accounting, auto-close to `'closed'` iff `heldCents === 0n`, and the principal conservation invariant `heldCents + releasedCents + refundedCents === principalCents` after every step.
- [x] 3.4 Add tests for `'freeze'` and `'unfreeze'` lifecycle: `'funded'` -> `'frozen'` blocks `'release'`/`'refund'`, `'frozen'` -> `'funded'` re-enables disbursements, invalid source states throw `Error`, and non-zero `amountCents` (`1n`, `-1n`) on `'freeze'`/`'unfreeze'` throw `Error`.
- [x] 3.5 Add tests for validation and terminal state rejection: empty `eventId`, disbursement `amountCents` `< 1n` (`0n`, `-10n`) or `> heldCents`, and any new `eventId` applied to a `'closed'` ledger throw `Error`.
- [x] 3.6 Add tests for idempotency and immutability: replaying an existing `eventId` in `'funded'`, `'frozen'`, and `'closed'` states (even with differing `action` or `amountCents`) returns the exact `ledger` reference unchanged without throwing, and valid transitions never mutate the input `ledger` or its `appliedEventIds` array.

## Phase 4: Verification

- [x] 4.1 Run `node --test tests/escrow.test.ts` (and Node TypeScript type-stripping / type-check verification) and confirm all tests pass without skipped or relaxed assertions.
- [x] 4.2 Toggle all completed checklist items in `tasks.md` from `- [ ]` to `- [x]`.
# tasks.md
# Tasks: Escrow Ledger (`src/escrow.ts`)

## 1. Public Types & Module Setup (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` using Node-native TypeScript (`erasableSyntaxOnly`, no `enum`, `namespace`, or parameter properties) and define exported types `EscrowState` (`'funded' | 'frozen' | 'closed'`) and `ActionKind` (`'release' | 'refund' | 'freeze' | 'unfreeze'`).
- [x] 1.2 Define exported `readonly` interfaces `EscrowEvent` (`eventId: string`, `action: ActionKind`, `amountCents: bigint`) and `EscrowLedger` (`principalCents: bigint`, `heldCents: bigint`, `releasedCents: bigint`, `refundedCents: bigint`, `state: EscrowState`, `appliedEventIds: readonly string[]`).

## 2. Core Implementation (`src/escrow.ts`)

- [x] 2.1 Implement `openEscrow(principalCents: bigint): EscrowLedger` validating `principalCents > 0n` (throwing a descriptive `Error` on `<= 0n` per `REQ-1.1`) and returning an initialized `'funded'` `EscrowLedger` with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []` (`REQ-1.2`).
- [x] 2.2 Implement internal shared helper `applyDisbursement(ledger, event, target: 'releasedCents' | 'refundedCents')` enforcing `ledger.state === 'funded'` (`REQ-4.1`) and `1n <= event.amountCents <= ledger.heldCents` (`REQ-4.2`), updating `heldCents` and the target balance (`REQ-4.3`, `REQ-4.4`), transitioning `state` to `'closed'` when `heldCents` reaches `0n` (`REQ-4.5`), and appending `event.eventId` without mutating `ledger` (`REQ-2.2`, `REQ-5.1`).
- [x] 2.3 Implement internal shared helper `applyStateControl(ledger, event, expectedState, nextState)` enforcing `event.amountCents === 0n` (`REQ-3.1`) and `ledger.state === expectedState` (`REQ-3.3`, `REQ-3.5`), transitioning `state` to `nextState` with balances unchanged (`REQ-3.2`, `REQ-3.4`), and appending `event.eventId` without mutating `ledger` (`REQ-2.2`).
- [x] 2.4 Define the `ACTION_HANDLERS: Record<ActionKind, ActionHandler>` lookup table mapping `'release'`, `'refund'`, `'freeze'`, and `'unfreeze'` to `applyDisbursement` and `applyStateControl`.
- [x] 2.5 Implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` checking `ledger.appliedEventIds.includes(event.eventId)` first to return `ledger` unchanged for idempotent replays in any state (`REQ-2.1`), then dispatching via `ACTION_HANDLERS[event.action]`.

## 3. Unit Testing & Verification (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` with a conservation helper asserting `heldCents + releasedCents + refundedCents === principalCents` (`REQ-5.1`).
- [x] 3.2 Add tests for `openEscrow` covering valid positive `bigint` initialization (`REQ-1.2`) and `Error` throwing on `0n` and negative `bigint` principals (`REQ-1.1`).
- [x] 3.3 Add tests for partial and full `'release'` and `'refund'` disbursements, verifying balance updates, `'funded'` retention while `heldCents > 0n`, automatic `'closed'` transition when `heldCents === 0n`, and conservation invariant (`REQ-4.3`, `REQ-4.4`, `REQ-4.5`, `REQ-5.1`).
- [x] 3.4 Add tests for `'freeze'` and `'unfreeze'` controls: valid `0n` transitions between `'funded'` and `'frozen'`, blocking `'release'` / `'refund'` / `'freeze'` while `'frozen'`, rejecting non-zero `amountCents` (`REQ-3.1`), and rejecting invalid source states (`REQ-3.3`, `REQ-3.5`).
- [x] 3.5 Add tests for disbursement bounds (`0n`, `-1n`, `> heldCents` throwing `Error` per `REQ-4.2`) and rejecting new events on `'closed'` ledgers (`REQ-4.1`, `REQ-3.3`, `REQ-3.5`).
- [x] 3.6 Add tests for idempotency (`REQ-2.1`) across `'funded'`, `'frozen'`, and `'closed'` states (including conflicting payloads for an already-applied `eventId`) and non-mutation (`REQ-2.2`) of prior `EscrowLedger` instances and `appliedEventIds` arrays.
- [x] 3.7 Run `node --test tests/escrow.test.ts` and `tsc --noEmit` (with `erasableSyntaxOnly`) to verify all tests pass and types check cleanly.

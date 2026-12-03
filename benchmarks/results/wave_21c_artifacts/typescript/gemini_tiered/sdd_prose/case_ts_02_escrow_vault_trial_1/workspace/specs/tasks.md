# Tasks: Deterministic Escrow Ledger (`src/escrow.ts`)

## Phase 1: Core Types & Ledger Constructor (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` with exported Node-native (`erasableSyntaxOnly`) types (`EscrowState`, `ActionKind`) and `readonly` interfaces (`EscrowEvent`, `EscrowLedger`) matching `spec.md` verbatim, with explicit types and no `any`.
- [x] 1.2 Implement `openEscrow(principalCents: bigint): EscrowLedger` validating `principalCents > 0n` (throwing a descriptive `Error` for `0n` or negative values) and returning a new `'funded'` `EscrowLedger` with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []` (`REQ-01`, `REQ-02`).

## Phase 2: Validation Helpers & Table-Driven Reducer (`src/escrow.ts`)

- [x] 2.1 Implement private validation helpers (`assertExpectedState`, `assertZeroAmount`, `assertTransferAmount`) throwing descriptive `Error` instances for invalid state transitions, non-zero freeze/unfreeze amounts, and out-of-range release/refund amounts (`REQ-06`, `REQ-08`, `REQ-10`, `REQ-11`, `REQ-12`).
- [x] 2.2 Implement private action handlers (`handleRelease`, `handleRefund`, `handleFreeze`, `handleUnfreeze`) and the `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` lookup table using exact `bigint` arithmetic, preserving principal conservation and setting `state` to `'closed'` if and only if `heldCents === 0n` (`REQ-07`, `REQ-09`, `REQ-13`, `REQ-14`, `REQ-15`, `REQ-16`, `REQ-17`).
- [x] 2.3 Implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` checking idempotent `eventId` replay first (returning `ledger` unchanged in `'funded'`, `'frozen'`, or `'closed'` states), rejecting empty `eventId`, guarding runtime `ACTION_HANDLERS` lookup, building a fresh `appliedEventIds` array without mutating inputs, and dispatching to the action handler (`REQ-03`, `REQ-04`, `REQ-05`).

## Phase 3: Unit Test Suite (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`, including a shared `assertLedgerInvariants(ledger: EscrowLedger): void` helper verifying `heldCents + releasedCents + refundedCents === principalCents`, non-negative balances, and `(state === 'closed') === (heldCents === 0n)` (`REQ-15`, `REQ-16`, `REQ-18`).
- [x] 3.2 Add unit tests for `openEscrow` covering valid positive `bigint` principals (including values above `Number.MAX_SAFE_INTEGER`) and rejection of `0n` and negative principals (`REQ-01`, `REQ-02`, `REQ-17`).
- [x] 3.3 Add unit tests for `release` and `refund` transitions covering partial release, partial refund followed by remaining release closing the ledger, full refund closing the ledger immediately, out-of-range amounts (`0n`, `-1n`, `heldCents + 1n`), and rejection in `'frozen'` and `'closed'` states (`REQ-11`–`REQ-16`).
- [x] 3.4 Add unit tests for `freeze` and `unfreeze` transitions covering `funded -> frozen -> funded` with `amountCents: 0n`, rejection of non-zero amounts (`1n`, `-1n`), and rejection of disallowed state transitions (`freeze` in `'frozen'`/`'closed'`, `unfreeze` in `'funded'`/`'closed'`) (`REQ-06`–`REQ-10`).
- [x] 3.5 Add unit tests for idempotency and immutability covering duplicate `eventId` replays returning the exact `ledger` unchanged across `'funded'`, `'frozen'`, and `'closed'` states, empty `eventId` rejection, and non-mutation of prior `EscrowLedger` instances and `appliedEventIds` arrays (`REQ-03`, `REQ-04`, `REQ-05`).

## Phase 4: Verification & Compliance

- [x] 4.1 Execute the `node:test` suite (`tests/escrow.test.ts`) and verify all tests pass with zero failures.
- [x] 4.2 Verify `src/escrow.ts` and `tests/escrow.test.ts` comply with Node-native TypeScript (`erasableSyntaxOnly`), explicit parameter and return types, `readonly` interfaces, zero `any` usage, and exact `bigint` arithmetic (`REQ-17`, `REQ-18`).

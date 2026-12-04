# Tasks: Escrow Ledger (`src/escrow.ts`)

## Phase 1: Module Types & Ledger Initialization

- [x] 1.1 Create `src/escrow.ts` with Node-native TypeScript (`erasableSyntaxOnly`, explicit parameter/return types, no `any`) and define exported types `EscrowState`, `ActionKind`, `readonly` interface `EscrowEvent`, `readonly` interface `EscrowLedger`, and internal type `ActionHandler`.
- [x] 1.2 Implement `openEscrow(principalCents: bigint): EscrowLedger` validating `principalCents > 0n` (throwing a descriptive `Error` on `<= 0n` per REQ-01) and returning an initialized `'funded'` `EscrowLedger` with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []` (REQ-02).

## Phase 2: State Machine Helpers & Event Dispatch

- [x] 2.1 Implement `transitionHoldState(ledger, event, expectedState, targetState)` and `handleFreeze` / `handleUnfreeze` enforcing `event.amountCents === 0n` (REQ-04), valid source state (`'funded'` for `'freeze'`, `'frozen'` for `'unfreeze'` per REQ-06, REQ-08), and immutable state/event-ID updates (REQ-05, REQ-07, REQ-13).
- [x] 2.2 Implement `validateDisbursement(ledger, event)` and `handleRelease` / `handleRefund` enforcing `ledger.state === 'funded'` (REQ-09), `1n <= event.amountCents <= ledger.heldCents` (REQ-10), exact `bigint` cent updates, automatic transition to `'closed'` when `nextHeldCents === 0n` (REQ-11, REQ-12), and principal conservation without mutating inputs (REQ-13).
- [x] 2.3 Define the `ACTION_HANDLERS: Record<ActionKind, ActionHandler>` lookup table and implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with idempotency-first deduplication returning `ledger` unchanged when `ledger.appliedEventIds.includes(event.eventId)` in any state (REQ-03).

## Phase 3: Unit Tests (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` and `node:assert/strict` with tests for `openEscrow` valid positive principals (`10000n`, `1n`) and rejection of `0n` / negative principals (`-500n`) (REQ-01, REQ-02).
- [x] 3.2 Add unit tests for partial and full `release` and `refund` transitions, verifying exact `bigint` balances, `'funded'` vs. `'closed'` state transitions, `appliedEventIds` ordering, and `heldCents + releasedCents + refundedCents === principalCents` conservation (REQ-11, REQ-12, REQ-13).
- [x] 3.3 Add unit tests for `freeze` and `unfreeze` transitions, verifying `0n` amount enforcement, `'funded'` <-> `'frozen'` transitions, and `Error` throws on non-zero amounts or invalid source states (`'frozen'`, `'closed'`, `'funded'`) (REQ-04, REQ-05, REQ-06, REQ-07, REQ-08).
- [x] 3.4 Add unit tests for invalid disbursement rejections (`release` / `refund` in `'frozen'` or `'closed'` states, and `0n`, negative, or `> heldCents` amounts in `'funded'` state) (REQ-09, REQ-10).
- [x] 3.5 Add unit tests for idempotent `eventId` replay in `'funded'`, `'frozen'`, and `'closed'` states (even with mismatched `action` or out-of-bounds `amountCents`) and verify immutability of prior `EscrowLedger` snapshots and `appliedEventIds` arrays (REQ-03, REQ-13).

## Phase 4: Verification

- [x] 4.1 Run TypeScript typechecking (`erasableSyntaxOnly` compliance) and execute the `node:test` suite in `tests/escrow.test.ts`, confirming all tests pass without skipped or relaxed assertions.

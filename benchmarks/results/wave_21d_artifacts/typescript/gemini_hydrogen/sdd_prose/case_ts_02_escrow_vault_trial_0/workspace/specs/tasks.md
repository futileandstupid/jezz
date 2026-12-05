# tasks.md
# Tasks: Escrow Ledger (`src/escrow.ts`)

## 1. Core Types & Initialization (`src/escrow.ts`)

- [x] 1.1 Define and export `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` (`readonly` interfaces and erasable TypeScript types only) in `src/escrow.ts` matching `spec.md`.
- [x] 1.2 Implement `openEscrow(principalCents: bigint): EscrowLedger` in `src/escrow.ts`, throwing a descriptive `RangeError` when `principalCents <= 0n` (REQ-1.2) and returning an initialized `funded` ledger when `principalCents > 0n` (REQ-1.1).

## 2. State Machine & Event Application (`src/escrow.ts`)

- [x] 2.1 Implement the idempotency gate at the start of `applyEscrowEvent(ledger, event)` to return `ledger` unchanged when `ledger.appliedEventIds.includes(event.eventId)` in any state (`funded`, `frozen`, `closed`) (REQ-2.1).
- [x] 2.2 Implement the shared `applyDisbursement` helper for `'release'` and `'refund'` actions: validate `ledger.state === 'funded'` (REQ-4.1), validate `1n <= event.amountCents <= ledger.heldCents` (REQ-4.2), update `heldCents` and `releasedCents`/`refundedCents` with exact `bigint` arithmetic, set `state` to `'closed'` iff `nextHeldCents === 0n` (REQ-4.3, REQ-4.4), and return a new `EscrowLedger` with `event.eventId` appended to a fresh `appliedEventIds` array (REQ-5.1, REQ-5.2).
- [x] 2.3 Implement the shared `applyStateToggle` helper for `'freeze'` and `'unfreeze'` actions: validate `event.amountCents === 0n` (REQ-3.1), validate `ledger.state === expectedState` (`'funded'` for `freeze`, `'frozen'` for `unfreeze`) (REQ-3.3, REQ-3.5), and return a new `EscrowLedger` with the updated `state` and `event.eventId` appended immutably (REQ-3.2, REQ-3.4, REQ-5.2).
- [x] 2.4 Wire `ACTION_HANDLERS: Record<ActionKind, ActionHandler>` lookup-table dispatch and a defensive runtime guard for unknown actions in `applyEscrowEvent(ledger, event)`.

## 3. Unit Tests & Verification (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` and `node:assert/strict`, covering `openEscrow` with a valid positive principal (`10_000n`) and rejection of `0n` and negative principals (`-500n`).
- [x] 3.2 Add unit tests for `release` and `refund` flows: partial release, partial refund, full release/refund closing the escrow, mixed partial release + remaining refund closing the escrow, out-of-bounds amounts (`<= 0n`, `> heldCents`), and rejection in `frozen` and `closed` states.
- [x] 3.3 Add unit tests for `freeze` and `unfreeze` flows: freezing a `funded` ledger with `0n`, blocking `release`/`refund`/`freeze` while `frozen`, unfreezing back to `funded`, resuming disbursements after `unfreeze`, rejecting non-zero `amountCents`, and rejecting `freeze`/`unfreeze` in invalid states (including `closed`).
- [x] 3.4 Add unit tests for duplicate `eventId` idempotency across `funded`, `frozen`, and `closed` states, principal conservation (`heldCents + releasedCents + refundedCents === principalCents`), and immutability of input `ledger` and `appliedEventIds` on both valid and error paths.
- [x] 3.5 Run the `node:test` suite (`tests/escrow.test.ts`) and TypeScript (`erasableSyntaxOnly`) check to verify all tests and type checks pass.

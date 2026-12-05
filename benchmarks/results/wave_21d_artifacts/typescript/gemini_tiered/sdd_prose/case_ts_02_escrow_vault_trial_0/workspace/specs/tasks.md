# Implementation Tasks: Escrow Ledger (`src/escrow.ts`)

## 1. Public Types & Escrow Initialization (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` targeting Node-native TypeScript (`erasableSyntaxOnly`) with zero external dependencies and no `any` types, exporting `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` with `readonly` properties and `bigint` cent fields matching `spec.md` verbatim.
- [x] 1.2 Implement and export `openEscrow(principalCents: bigint): EscrowLedger` validating `principalCents > 0n` (throwing a descriptive `Error` for `0n` or negative values per REQ-01, REQ-02) and returning an immutable `'funded'` ledger with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []`.

## 2. State Machine, Action Handlers & Idempotent Reducer (`src/escrow.ts`)

- [x] 2.1 Implement the shared disbursement validator `validateDisbursement(ledger: EscrowLedger, event: EscrowEvent): void` enforcing `ledger.state === 'funded'` (REQ-09) and `1n <= event.amountCents <= ledger.heldCents` (REQ-10) with descriptive `Error` messages.
- [x] 2.2 Implement internal action handlers `handleRelease` and `handleRefund` using exact `bigint` arithmetic to update `heldCents` and `releasedCents`/`refundedCents`, transition `state` to `'closed'` when `nextHeldCents === 0n` (otherwise `'funded'`), append `event.eventId` to a newly allocated `appliedEventIds` array, and preserve principal conservation and immutability (REQ-11, REQ-12, REQ-13, REQ-14).
- [x] 2.3 Implement internal action handlers `handleFreeze` and `handleUnfreeze` enforcing `event.amountCents === 0n` (REQ-04), validating `ledger.state === 'funded'` for `'freeze'` (REQ-05, REQ-06) and `ledger.state === 'frozen'` for `'unfreeze'` (REQ-07, REQ-08), and returning a new immutable `EscrowLedger` with unchanged cent balances and `event.eventId` appended.
- [x] 2.4 Define the readonly lookup table `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` mapping `'release'`, `'refund'`, `'freeze'`, and `'unfreeze'` to their respective handlers.
- [x] 2.5 Implement and export `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` checking `ledger.appliedEventIds.includes(event.eventId)` first to return `ledger` unchanged across all states (`'funded'`, `'frozen'`, `'closed'`) for idempotent replay (REQ-03), then dispatching via `ACTION_HANDLERS` with a defensive `Error` for unsupported runtime actions.

## 3. Unit & Acceptance Tests (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` with strict typing (no `any`) and a helper asserting the principal conservation and non-negativity invariant (`heldCents + releasedCents + refundedCents === principalCents` and all balances `>= 0n`, REQ-13).
- [x] 3.2 Add tests for `openEscrow` covering valid positive principals (including large `bigint` values) and rejection of `0n` and negative principals (`-500n`) (REQ-01, REQ-02).
- [x] 3.3 Add tests for `'release'` and `'refund'` flows covering partial release, partial refund, mixed release and refund sequence transitioning to `'closed'` at `heldCents === 0n`, single full release closing immediately, and single full refund closing immediately (REQ-11, REQ-12, REQ-13).
- [x] 3.4 Add tests for `'freeze'` and `'unfreeze'` lifecycle transitions: freezing a `'funded'` ledger with `0n`, rejecting `'release'`/`'refund'` while `'frozen'`, unfreezing back to `'funded'` with `0n`, resuming disbursements after unfreeze, rejecting non-zero amounts (`1n`, `-1n`) on freeze/unfreeze, rejecting double-freeze on `'frozen'`, rejecting unfreeze on `'funded'`, and rejecting any new event on `'closed'` (REQ-04–REQ-09).
- [x] 3.5 Add tests for out-of-range disbursement amounts rejecting `0n`, negative amounts (`-100n`), and amounts exceeding `heldCents` (`heldCents + 1n`) for both `'release'` and `'refund'` (REQ-10).
- [x] 3.6 Add tests for idempotent replay verifying that replaying an already-applied `eventId` returns the exact `ledger` unchanged without throwing or duplicating `eventId` in `'funded'`, `'frozen'`, and `'closed'` states (REQ-03).
- [x] 3.7 Add tests for immutability verifying that prior `EscrowLedger` objects and their `appliedEventIds` arrays remain unmodified after subsequent valid and throwing `applyEscrowEvent` calls (REQ-14).

## 4. Verification & Final Checks

- [x] 4.1 Run `node --test tests/escrow.test.ts` and verify all unit and acceptance tests pass under Node-native TypeScript execution with zero errors.
- [x] 4.2 Verify `src/escrow.ts` and `tests/escrow.test.ts` comply with `erasableSyntaxOnly` (no `enum`, `namespace`, or parameter properties), contain no `any` annotations or floating-point arithmetic, and satisfy REQ-01 through REQ-14.

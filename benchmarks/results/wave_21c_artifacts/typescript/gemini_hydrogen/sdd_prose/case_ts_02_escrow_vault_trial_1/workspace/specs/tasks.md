# Tasks: Escrow Ledger (`src/escrow.ts`)

## Phase 1: Public Types & Ledger Initialization (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` with Node-native TypeScript (`erasableSyntaxOnly`) types `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` using `readonly` properties and `bigint` cent fields (no `enum`, no `any`, no floating-point arithmetic).
- [x] 1.2 Implement `openEscrow(principalCents: bigint): EscrowLedger` to validate `principalCents > 0n` (throwing a descriptive `Error` otherwise) and return a `'funded'` ledger with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []`.

## Phase 2: Event Application, State Machine & Helpers (`src/escrow.ts`)

- [x] 2.1 Implement the idempotency guard at the start of `applyEscrowEvent(ledger, event)` so duplicate `event.eventId` values in `ledger.appliedEventIds` return `ledger` unchanged across `'funded'`, `'frozen'`, and `'closed'` states.
- [x] 2.2 Implement the shared `applyStateTransition` helper to validate `event.amountCents === 0n` and `ledger.state === expectedState` (throwing descriptive `Error`s on mismatch) and return a new immutable `EscrowLedger` with `nextState` and `event.eventId` appended to a new `appliedEventIds` array.
- [x] 2.3 Implement `applySettlement(ledger, event, kind)` to validate `ledger.state === 'funded'` and `1n <= event.amountCents <= ledger.heldCents` (throwing descriptive `Error`s otherwise), update `heldCents` and `releasedCents` or `refundedCents` with exact `bigint` arithmetic, transition `state` to `'closed'` iff `nextHeldCents === 0n`, and append `event.eventId` immutably.
- [x] 2.4 Wire `ACTION_HANDLERS` (`Record<ActionKind, ActionHandler>`) in `applyEscrowEvent` to dispatch `'freeze'`, `'unfreeze'`, `'release'`, and `'refund'` without long `if/else` chains.

## Phase 3: Unit Test Suite (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`.
- [x] 3.2 Add tests for `openEscrow` (REQ-1): valid positive `bigint` initialization and throwing `Error` on `0n` and negative principals.
- [x] 3.3 Add tests for idempotent event replay (REQ-2): replaying an existing `eventId` in `'funded'`, `'frozen'`, and `'closed'` states returns the exact `ledger` unchanged without throwing.
- [x] 3.4 Add tests for freeze/unfreeze transitions (REQ-3): valid `'funded' -> 'frozen' -> 'funded'` cycle with `0n`, non-zero `amountCents` rejection, and invalid-state `freeze`/`unfreeze` rejection.
- [x] 3.5 Add tests for release/refund settlements & auto-close (REQ-4): partial `release` and `refund` transitions, final settlement closing the ledger when `heldCents === 0n`, rejection in `'frozen'`/`'closed'` states, and rejection for `0n`, negative, or `> heldCents` amounts.
- [x] 3.6 Add tests for conservation & immutability (REQ-5): assert `heldCents + releasedCents + refundedCents === principalCents` after every transition and verify input `ledger` and `appliedEventIds` remain unmutated.

## Phase 4: Verification

- [x] 4.1 Run Node TypeScript type-checking (`erasableSyntaxOnly`) and execute `node --test tests/escrow.test.ts`, verifying all tests pass.

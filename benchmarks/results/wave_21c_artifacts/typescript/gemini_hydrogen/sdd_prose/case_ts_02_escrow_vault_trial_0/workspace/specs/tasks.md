# Tasks: Escrow Ledger (`src/escrow.ts`)

## Phase 1: Module Types & Ledger Initialization (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` using Node-native TypeScript (`erasableSyntaxOnly`) with zero `any` types and no floating-point arithmetic.
- [x] 1.2 Define and export `EscrowState` (`'funded' | 'frozen' | 'closed'`), `ActionKind` (`'release' | 'refund' | 'freeze' | 'unfreeze'`), `readonly` `EscrowEvent`, and `readonly` `EscrowLedger` interfaces matching the exact field names and `bigint` types in `spec.md`.
- [x] 1.3 Implement and export `openEscrow(principalCents: bigint): EscrowLedger` to validate `principalCents > 0n` (throwing a descriptive `Error` when `<= 0n`) and return an initialized `'funded'` ledger with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []`.

## Phase 2: Event Application, State Machine & Immutability (`src/escrow.ts`)

- [x] 2.1 Implement idempotency short-circuit in `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` so duplicate `event.eventId` values in `ledger.appliedEventIds` return `ledger` unchanged across `'funded'`, `'frozen'`, and `'closed'` states without throwing.
- [x] 2.2 Implement parameterized `applyFreezeTransition` helper to validate `event.amountCents === 0n` and expected source state (`'funded'` for `'freeze'`, `'frozen'` for `'unfreeze'`), throwing a descriptive `Error` on invalid state or non-zero amount, and returning a new immutable `EscrowLedger` with updated `state` and appended `appliedEventIds`.
- [x] 2.3 Implement parameterized `applySettlement` helper for `'release'` and `'refund'` actions to validate `ledger.state === 'funded'` and `1n <= event.amountCents <= ledger.heldCents`, update `heldCents` and the target settlement bucket (`releasedCents` or `refundedCents`) using exact `bigint` arithmetic, transition `state` to `'closed'` iff `heldCents === 0n`, and return a new immutable `EscrowLedger` with `event.eventId` appended to `appliedEventIds`.
- [x] 2.4 Wire `ACTION_HANDLERS` lookup table (`Record<ActionKind, (ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger>`) in `applyEscrowEvent` to dispatch actions cleanly and throw a descriptive `Error` for any unknown runtime action.

## Phase 3: Unit Tests (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`.
- [x] 3.2 Add tests for `openEscrow` covering valid positive `bigint` initialization (`REQ-1.1`) and rejection of `0n` and negative `bigint` principals (`REQ-1.2`).
- [x] 3.3 Add tests for idempotent duplicate `eventId` handling across `'funded'`, `'frozen'`, and `'closed'` states, including duplicates with differing actions or amounts (`REQ-2.1`).
- [x] 3.4 Add tests for `freeze` and `unfreeze` transitions, verifying `0n` amount requirement, valid state transitions (`'funded' -> 'frozen' -> 'funded'`), and `Error` throws on non-zero amounts or invalid states (`REQ-3.1`–`REQ-3.5`).
- [x] 3.5 Add tests for partial and full `release` and `refund` operations, verifying automatic transition to `'closed'` when `heldCents` reaches `0n`, rejection in `'frozen'`/`'closed'` states, and rejection for `0n`, negative, or `> heldCents` amounts (`REQ-4.1`–`REQ-4.4`).
- [x] 3.6 Add tests verifying strict principal conservation (`heldCents + releasedCents + refundedCents === principalCents`) and input immutability (`ledger` and `ledger.appliedEventIds` remain unmutated) across all operations (`REQ-5.1`, `REQ-5.2`).

## Phase 4: Verification

- [x] 4.1 Run `node --test` against `tests/escrow.test.ts` and TypeScript type-checking (`erasableSyntaxOnly`) to confirm all tests and checks pass.

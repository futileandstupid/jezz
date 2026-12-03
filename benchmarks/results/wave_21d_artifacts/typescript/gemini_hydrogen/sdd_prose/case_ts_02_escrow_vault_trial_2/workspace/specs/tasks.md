# Tasks: Escrow Ledger (`src/escrow.ts`)

## Phase 1: Core Types & Initialization (`src/escrow.ts`)

- [ ] 1.1 Create `src/escrow.ts` with Node-native TypeScript (`erasableSyntaxOnly`) types `EscrowState` (`'funded' | 'frozen' | 'closed'`), `ActionKind` (`'release' | 'refund' | 'freeze' | 'unfreeze'`), `EscrowEvent`, and `EscrowLedger` using `readonly` properties, `bigint` cent fields, and zero `any` types.
- [ ] 1.2 Implement `openEscrow(principalCents: bigint): EscrowLedger` to validate `principalCents > 0n` (throwing a descriptive `Error` for `0n` or negative values) and return an immutable `'funded'` `EscrowLedger` with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []`.

## Phase 2: Event Application & State Transitions (`src/escrow.ts`)

- [ ] 2.1 Implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with an upfront idempotency check that returns `ledger` unchanged (without throwing or mutating) when `event.eventId` is already present in `ledger.appliedEventIds` across `'funded'`, `'frozen'`, and `'closed'` states.
- [ ] 2.2 Implement the `applyFreezeTransition` helper to enforce `event.amountCents === 0n` and expected source state (`'funded'` for `'freeze'`, `'frozen'` for `'unfreeze'`), returning a new immutable `EscrowLedger` with updated `state` and `event.eventId` appended to `appliedEventIds`.
- [ ] 2.3 Implement the `applyDisbursement` helper for `'release'` and `'refund'` actions to enforce `ledger.state === 'funded'` and `1n <= event.amountCents <= ledger.heldCents`, update `heldCents` and `releasedCents` or `refundedCents` using exact `bigint` arithmetic, transition `state` to `'closed'` iff `nextHeldCents === 0n`, and preserve `heldCents + releasedCents + refundedCents === principalCents`.
- [ ] 2.4 Wire `ActionKind` dispatch in `applyEscrowEvent` using a `Record<ActionKind, ...>` lookup table (throwing a descriptive `Error` for any unknown runtime action) and ensure input `ledger` and `ledger.appliedEventIds` are never mutated.

## Phase 3: Unit Tests (`tests/escrow.test.ts`)

- [ ] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` with tests for `openEscrow` (valid positive `bigint` principal initialization and rejection of `0n` and negative principals).
- [ ] 3.2 Add unit tests for partial and full `'release'` and `'refund'` transitions, verifying exact `bigint` balances, `'closed'` transition only when `heldCents === 0n`, and the cent conservation invariant `heldCents + releasedCents + refundedCents === principalCents`.
- [ ] 3.3 Add unit tests for idempotency on duplicate `eventId` across `'funded'`, `'frozen'`, and `'closed'` states, confirming the exact `ledger` reference is returned unchanged even when the duplicate event has otherwise invalid fields.
- [ ] 3.4 Add unit tests for `'freeze'` and `'unfreeze'` transitions, verifying `0n` success paths, rejection of non-zero `amountCents`, and rejection from invalid states (`'frozen'`/`'closed'` for `'freeze'`, `'funded'`/`'closed'` for `'unfreeze'`).
- [ ] 3.5 Add unit tests for disbursement error cases (`'release'`/`'refund'` in `'frozen'` or `'closed'` states, and `amountCents` equal to `0n`, negative, or greater than `heldCents`) and verify input `ledger` and `appliedEventIds` remain unmutated after every call.

## Phase 4: Verification

- [ ] 4.1 Run TypeScript type-checking (`erasableSyntaxOnly` compatibility) and execute `tests/escrow.test.ts` with `node --test`, confirming all tests pass.

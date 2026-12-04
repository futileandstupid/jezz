# tasks.md
# Tasks: Escrow Ledger (`src/escrow.ts`)

## Phase 1: Module Types & Ledger Initialization (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` with `erasableSyntaxOnly`-compatible `EscrowState` (`'funded' | 'frozen' | 'closed'`) and `ActionKind` (`'release' | 'refund' | 'freeze' | 'unfreeze'`) types, and `readonly` interfaces `EscrowEvent` and `EscrowLedger` with explicit `bigint` and `readonly string[]` types (no `any`).
- [x] 1.2 Implement `openEscrow(principalCents: bigint): EscrowLedger` to throw a descriptive `Error` when `principalCents <= 0n` (`REQ-001`) and return a newly allocated `'funded'` `EscrowLedger` with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []` (`REQ-002`, `REQ-003`).

## Phase 2: State-Transition Helpers & Event Application (`src/escrow.ts`)

- [x] 2.1 Implement the `applyDisbursement` helper to validate `ledger.state === 'funded'` (`REQ-010`) and `1n <= event.amountCents <= ledger.heldCents` (`REQ-011`), compute exact `bigint` updates to `heldCents` and `releasedCents` or `refundedCents`, transition `state` to `'closed'` iff `nextHeldCents === 0n` (`REQ-012`, `REQ-013`), conserve `principalCents` (`REQ-003`), and return a new `EscrowLedger` with `event.eventId` appended immutably (`REQ-014`).
- [x] 2.2 Implement the `applyStateToggle` helper to validate `event.amountCents === 0n` (`REQ-005`) and `ledger.state === expectedState` (`REQ-007`, `REQ-009`), transition between `'funded'` and `'frozen'` (`REQ-006`, `REQ-008`), and return a new `EscrowLedger` with unchanged balances and `event.eventId` appended immutably (`REQ-014`).
- [x] 2.3 Define `ActionHandler` and the `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` lookup table, and implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with an upfront idempotency check returning `ledger` unchanged when `ledger.appliedEventIds.includes(event.eventId)` in any state (`REQ-004`).

## Phase 3: Unit & Scenario Test Suite (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` and `node:assert/strict`, adding tests for `openEscrow` valid `bigint` initialization (`REQ-002`) and descriptive `Error` throws for `0n` and negative principals (`REQ-001`).
- [x] 3.2 Add tests for partial and full `'release'` and `'refund'` sequences, verifying exact `bigint` balances, automatic `'closed'` transition at `heldCents === 0n`, and the conservation invariant `heldCents + releasedCents + refundedCents === principalCents` (`REQ-003`, `REQ-012`, `REQ-013`).
- [x] 3.3 Add tests for `'freeze'` and `'unfreeze'` transitions with `amountCents: 0n`, blocking `'release'` and `'refund'` while `'frozen'`, and rejecting non-zero amounts or invalid source states (`REQ-005`, `REQ-006`, `REQ-007`, `REQ-008`, `REQ-009`, `REQ-010`).
- [x] 3.4 Add tests for out-of-range `'release'`/`'refund'` amounts (`0n`, negative, `> heldCents`) and disbursement attempts on `'closed'` ledgers (`REQ-010`, `REQ-011`).
- [x] 3.5 Add tests for idempotent `eventId` replay across `'funded'`, `'frozen'`, and `'closed'` states (`REQ-004`) and verify that input `ledger` and `ledger.appliedEventIds` are never mutated (`REQ-014`).

## Phase 4: Verification

- [x] 4.1 Verify TypeScript compilation (`erasableSyntaxOnly` / type-checking with no `any`) and run `node --test tests/escrow.test.ts`, confirming all tests pass.

# Tasks: Escrow Ledger (`src/escrow.ts`)

## Phase 1: Public API Types & Escrow Initialization (`src/escrow.ts`)

- [x] 1.1 Define and export `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` in `src/escrow.ts` using Node-native TypeScript (`erasableSyntaxOnly`), `readonly` interfaces, explicit type annotations, and zero `any` (REQ-017).
- [x] 1.2 Implement and export `openEscrow(principalCents: bigint): EscrowLedger` in `src/escrow.ts`, throwing a descriptive `RangeError` when `principalCents <= 0n` and returning a frozen `EscrowLedger` with `heldCents === principalCents`, `releasedCents === 0n`, `refundedCents === 0n`, `state === 'funded'`, and a frozen empty `appliedEventIds` array (REQ-001, REQ-002, REQ-015, REQ-016).

## Phase 2: State-Transition Handlers & Event Application (`src/escrow.ts`)

- [x] 2.1 Implement internal `handleFreeze` and `handleUnfreeze` handlers in `src/escrow.ts` enforcing `amountCents === 0n` (`RangeError` otherwise), valid state preconditions (`'funded' -> 'frozen'` and `'frozen' -> 'funded'`, `Error` otherwise), and returning frozen new `EscrowLedger` instances with `event.eventId` appended to a new frozen `appliedEventIds` array (REQ-005, REQ-006, REQ-007, REQ-008, REQ-009, REQ-010, REQ-016).
- [x] 2.2 Implement internal `handleDisbursement(ledger, event, kind)` in `src/escrow.ts` for `'release'` and `'refund'`, enforcing `ledger.state === 'funded'`, `1n <= event.amountCents <= ledger.heldCents`, exact `bigint` arithmetic, automatic transition to `'closed'` when `nextHeldCents === 0n`, conservation invariant check (`nextHeldCents + nextReleasedCents + nextRefundedCents === ledger.principalCents`), and immutable frozen return values (REQ-011, REQ-012, REQ-013, REQ-014, REQ-015, REQ-016).
- [x] 2.3 Define the `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` lookup table and implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with empty/whitespace `eventId` validation, state-agnostic idempotency short-circuit returning `ledger` unchanged when `event.eventId` is already in `ledger.appliedEventIds`, and defensive unknown-action error handling (REQ-003, REQ-004).

## Phase 3: Unit Test Suite (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` and `node:assert/strict` (importing `../src/escrow.ts` with explicit types and zero `any`) and add tests for `openEscrow` valid initialization (including `bigint` values above `Number.MAX_SAFE_INTEGER`) and rejection of `0n` and negative principals (REQ-001, REQ-002, REQ-015, REQ-017).
- [x] 3.2 Add unit tests in `tests/escrow.test.ts` for partial and full `release` and `refund` disbursements, mixed release+refund closing the ledger at `heldCents === 0n`, exact `bigint` conservation (`heldCents + releasedCents + refundedCents === principalCents`), and rejection of out-of-range amounts (`0n`, negative, `heldCents + 1n`) and disbursements while `'frozen'` or `'closed'` (REQ-011, REQ-012, REQ-013, REQ-014, REQ-015).
- [x] 3.3 Add unit tests in `tests/escrow.test.ts` for `freeze` and `unfreeze` transitions, rejection of non-zero `amountCents` (`1n`, `-1n`), and rejection of invalid state transitions (`freeze` in `'frozen'`/`'closed'`, `unfreeze` in `'funded'`/`'closed'`) (REQ-005, REQ-006, REQ-007, REQ-008, REQ-009, REQ-010).
- [x] 3.4 Add unit tests in `tests/escrow.test.ts` for empty/whitespace-only `eventId` rejection, idempotent replay of duplicate `eventId` returning the exact same `ledger` reference unchanged in `'funded'`, `'frozen'`, and `'closed'` states, and non-mutation of input `ledger` objects and `appliedEventIds` arrays across transitions (REQ-003, REQ-004, REQ-016).

## Phase 4: Verification

- [x] 4.1 Execute `node --test tests/escrow.test.ts` and verify all tests pass with strict `erasableSyntaxOnly` TypeScript compliance and zero `any` types (REQ-017).

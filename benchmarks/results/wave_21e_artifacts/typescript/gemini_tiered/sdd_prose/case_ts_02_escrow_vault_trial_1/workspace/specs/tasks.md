# Implementation Tasks: Escrow Ledger (`src/escrow.ts`)

## Phase 1: Core Types & Ledger Initialization (`src/escrow.ts`)

- [ ] 1.1 Create `src/escrow.ts` using Node-native TypeScript (`erasableSyntaxOnly`, strict typing, no `any`, no `enum`) and export `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` with `readonly` properties and `bigint` monetary fields.
- [ ] 1.2 Implement and export `openEscrow(principalCents: bigint): EscrowLedger` to reject `principalCents <= 0n` with a descriptive `Error` (REQ-02) and return an initialized `'funded'` ledger snapshot with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []` (REQ-01).

## Phase 2: Event Application & Table-Driven Action Handlers (`src/escrow.ts`)

- [ ] 2.1 Implement internal immutable and validation helpers: `appendEventId` (non-mutating array copy per REQ-14), `assertFundedForDisbursement` (state `'funded'` and `1n <= amountCents <= heldCents` guards per REQ-09, REQ-10), and `assertZeroAmountForHoldAction` (`amountCents === 0n` guard per REQ-04).
- [ ] 2.2 Define the `ActionHandler` internal type and `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` lookup table implementing pure, immutable handlers for `'release'` (REQ-11), `'refund'` (REQ-12), `'freeze'` (REQ-05, REQ-06), and `'unfreeze'` (REQ-07, REQ-08), transitioning state to `'closed'` if and only if `nextHeldCents === 0n` (REQ-13).
- [ ] 2.3 Implement and export `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with an idempotency-first check (`ledger.appliedEventIds.includes(event.eventId)`) that returns `ledger` unchanged in all states (REQ-03), followed by `ACTION_HANDLERS` lookup dispatch and a descriptive `Error` for any unsupported runtime action.

## Phase 3: Unit & Invariant Test Suite (`tests/escrow.test.ts`)

- [ ] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`, adding tests for `openEscrow` covering positive `bigint` principals (`1n`, `10_000n`, values exceeding `Number.MAX_SAFE_INTEGER`) and rejection of `0n` and negative principals (`-1n`, `-500n`).
- [ ] 3.2 Add tests for `'release'` and `'refund'` flows covering partial release, full release closing the escrow, mixed partial release and remaining refund closing the escrow, and rejection of out-of-range amounts (`0n`, `-1n`, `heldCents + 1n`).
- [ ] 3.3 Add tests for `'freeze'` and `'unfreeze'` flows covering `'funded' -> 'frozen' -> 'funded'` transitions with `amountCents === 0n`, subsequent disbursement after unfreeze, rejection of non-zero amounts (`1n`, `-1n`), and rejection of invalid state transitions across `'funded'`, `'frozen'`, and `'closed'` states.
- [ ] 3.4 Add idempotency tests verifying that replaying an existing `eventId` in `'funded'`, `'frozen'`, and `'closed'` states returns `ledger` unchanged without throwing, even when the duplicate event specifies a different action or amount.
- [ ] 3.5 Add immutability and conservation invariant tests verifying that input `ledger` objects and `appliedEventIds` arrays are never mutated and that `heldCents + releasedCents + refundedCents === principalCents` and `(state === 'closed') === (heldCents === 0n)` hold after every transition in multi-step sequences.

## Phase 4: Verification

- [ ] 4.1 Run the TypeScript typecheck (with `erasableSyntaxOnly` compatibility) and execute the `node:test` suite (`tests/escrow.test.ts`), confirming all tests pass with zero warnings or errors.

# Escrow Ledger Implementation Tasks (`tasks.md`)

## Phase 1: Core Types & Initialization (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` targeting Node-native TypeScript (`erasableSyntaxOnly`, explicit type annotations, no `any`) and export `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` with `readonly` properties and `bigint` monetary fields matching `spec.md`.
- [x] 1.2 Implement `openEscrow(principalCents: bigint): EscrowLedger` validating `principalCents > 0n` (throwing a descriptive `Error` when `principalCents <= 0n`) and returning an immutable `'funded'` ledger with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []` (`REQ-01`, `REQ-02`).

## Phase 2: Action Dispatch & State Transitions (`src/escrow.ts`)

- [x] 2.1 Implement internal helpers `validateMonetaryAction(ledger: EscrowLedger, event: EscrowEvent): bigint` and `resolvePostDisbursementState(nextHeldCents: bigint): EscrowState` enforcing `'funded'` state, `1n <= event.amountCents <= ledger.heldCents`, and the closed-state bijection (`nextHeldCents === 0n ? 'closed' : 'funded'`) (`REQ-10`, `REQ-11`, `REQ-12`, `REQ-13`).
- [x] 2.2 Implement internal helper `applyStatusTransition(ledger: EscrowLedger, event: EscrowEvent, requiredState: EscrowState, targetState: EscrowState): EscrowLedger` enforcing `event.amountCents === 0n`, `ledger.state === requiredState`, unchanged cent balances, and an immutable new `appliedEventIds` array (`REQ-04`, `REQ-05`, `REQ-06`, `REQ-07`, `REQ-08`, `REQ-09`, `REQ-14`).
- [x] 2.3 Implement action handlers (`handleRelease`, `handleRefund`, `handleFreeze`, `handleUnfreeze`) and register them in `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` without long `if`/`else if` chains (`REQ-04`–`REQ-14`).
- [x] 2.4 Implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with the idempotency gate (`ledger.appliedEventIds.includes(event.eventId)`) checked first so duplicate events return `ledger` unchanged in any state (`REQ-03`), followed by an `Object.hasOwn(ACTION_HANDLERS, event.action)` check and handler dispatch preserving immutability and principal conservation (`REQ-14`).

## Phase 3: Unit Test Suite (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` and `node:assert/strict` importing from `../src/escrow.ts`, and add tests for `openEscrow` covering positive principals (`10000n`, `1n`, and large `bigint` values exceeding `Number.MAX_SAFE_INTEGER`) and descriptive `Error` throws on `0n`, `-1n`, and `-500n` (`REQ-01`, `REQ-02`).
- [x] 3.2 Add unit tests for `'release'` and `'refund'` covering partial release, full release closing the escrow, partial refund, combined partial release plus remaining refund closing the escrow, and descriptive `Error` throws for out-of-range amounts (`0n`, `-10n`, `heldCents + 1n`) (`REQ-10`, `REQ-11`, `REQ-12`, `REQ-13`).
- [x] 3.3 Add unit tests for `'freeze'` and `'unfreeze'` covering `'funded' -> 'frozen'` and `'frozen' -> 'funded'` with `amountCents: 0n`, blocking `'release'` and `'refund'` while `'frozen'`, resuming disbursements after `'unfreeze'`, rejecting non-zero `amountCents` (`1n`, `-1n`), and rejecting invalid state transitions (`'freeze'` in `'frozen'`/`'closed'`, `'unfreeze'` in `'funded'`/`'closed'`, and `'release'`/`'refund'` in `'closed'`) (`REQ-04`–`REQ-10`).
- [x] 3.4 Add unit tests for idempotent duplicate `eventId` replay across `'funded'`, `'frozen'`, and `'closed'` states verifying no `Error` is thrown, balances/state remain unchanged, and `eventId` is not duplicated in `appliedEventIds` (`REQ-03`).
- [x] 3.5 Add unit tests verifying snapshot immutability (prior `EscrowLedger` fields and `appliedEventIds` array remain unmutated), conservation of principal (`heldCents + releasedCents + refundedCents === principalCents`), and closed-state bijection (`state === 'closed' <=> heldCents === 0n`) across multi-step sequences (`REQ-14`).

## Phase 4: Verification & Compliance

- [x] 4.1 Run the `node:test` suite (`tests/escrow.test.ts`) and TypeScript type-checking (`erasableSyntaxOnly`) to confirm all tests and checks pass without errors.
- [x] 4.2 Review `src/escrow.ts` and `tests/escrow.test.ts` against `spec.md` and `design.md` (exact API contract, `bigint`-only monetary arithmetic, table-driven dispatch, immutability, descriptive error messages) and verify every checklist item is complete.

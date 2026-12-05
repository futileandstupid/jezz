# tasks.md
# Escrow Ledger Implementation & Verification Tasks

## Phase 1: Module & Type Definitions (`src/escrow.ts`)

- [ ] 1.1 Create `src/escrow.ts` targeting Node-native TypeScript (`erasableSyntaxOnly`, explicit parameter/return types, `readonly` properties, no `any`, no `enum`).
- [ ] 1.2 Define and export public types `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` matching `spec.md` and `design.md` verbatim.
- [ ] 1.3 Define internal `ActionHandler` type `(ledger: EscrowLedger, event: EscrowEvent) => EscrowLedger`.

## Phase 2: Core State Transitions & Helpers (`src/escrow.ts`)

- [ ] 2.1 Implement `openEscrow(principalCents: bigint): EscrowLedger` to validate `principalCents > 0n` (throwing `RangeError` otherwise, REQ-1) and return an initialized `'funded'` `EscrowLedger` with `heldCents === principalCents`, `0n` released/refunded, and empty `appliedEventIds` (REQ-2).
- [ ] 2.2 Implement `applyFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` to require `event.amountCents === 0n` (`RangeError` otherwise, REQ-4) and `ledger.state === 'funded'` (`Error` otherwise, REQ-6), returning a new `'frozen'` ledger with `event.eventId` appended (REQ-5).
- [ ] 2.3 Implement `applyUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` to require `event.amountCents === 0n` (`RangeError` otherwise, REQ-4) and `ledger.state === 'frozen'` (`Error` otherwise, REQ-8), returning a new `'funded'` ledger with `event.eventId` appended (REQ-7).
- [ ] 2.4 Implement shared `applyDisbursement(ledger: EscrowLedger, event: EscrowEvent, target: 'releasedCents' | 'refundedCents'): EscrowLedger` helper to require `ledger.state === 'funded'` (`Error` otherwise, REQ-9) and `1n <= event.amountCents <= ledger.heldCents` (`RangeError` otherwise, REQ-10), update `heldCents` and the target balance with exact `bigint` arithmetic, transition to `'closed'` iff `nextHeldCents === 0n` (REQ-11, REQ-12), preserve principal conservation (REQ-13), and append `event.eventId` without mutating inputs.
- [ ] 2.5 Define the `ACTION_HANDLERS: Record<ActionKind, ActionHandler>` lookup table mapping `'release'`, `'refund'`, `'freeze'`, and `'unfreeze'` to their respective handlers.
- [ ] 2.6 Implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with an idempotency short-circuit returning `ledger` unchanged when `ledger.appliedEventIds.includes(event.eventId)` in any state (REQ-3), followed by `ACTION_HANDLERS` dispatch and a defensive guard for unsupported actions.

## Phase 3: Unit Tests & Verification (`tests/escrow.test.ts`)

- [ ] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict`.
- [ ] 3.2 Add unit tests for `openEscrow` covering valid positive `bigint` principals and rejection of `0n` and negative principals (REQ-1, REQ-2).
- [ ] 3.3 Add unit tests for idempotency verifying duplicate `eventId` returns the exact `ledger` unchanged in `'funded'`, `'frozen'`, and `'closed'` states even with differing action or amount (REQ-3).
- [ ] 3.4 Add unit tests for `'freeze'` and `'unfreeze'` covering valid transitions, non-zero `amountCents` rejection, and invalid state transitions (`'frozen'`/`'closed'` for freeze, `'funded'`/`'closed'` for unfreeze) (REQ-4, REQ-5, REQ-6, REQ-7, REQ-8).
- [ ] 3.5 Add unit tests for `'release'` and `'refund'` covering partial and full disbursements, automatic transition to `'closed'` when `heldCents === 0n`, principal conservation (`heldCents + releasedCents + refundedCents === principalCents`), out-of-range amounts (`< 1n` or `> heldCents`), and blocked disbursements in `'frozen'` or `'closed'` states (REQ-9, REQ-10, REQ-11, REQ-12, REQ-13).
- [ ] 3.6 Add unit tests verifying immutability of prior `EscrowLedger` snapshots and their `appliedEventIds` arrays across subsequent `applyEscrowEvent` calls.
- [ ] 3.7 Run `node --test` (and TypeScript type-checking if configured) to verify all tests pass with zero errors and toggle completed items to `- [x]`.
# Tasks: Immutable Escrow Ledger (`src/escrow.ts`)

## 1. Public Types & Module Setup (`src/escrow.ts`)

- [ ] 1.1 Create `src/escrow.ts` targeting Node-native TypeScript (`erasableSyntaxOnly`) with zero external dependencies and no `any`, `enum`, `namespace`, or parameter properties.
- [ ] 1.2 Define and export the exact public types and `readonly` interfaces from `spec.md`: `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger`.

## 2. Escrow Initialization (`openEscrow`)

- [ ] 2.1 Implement and export `openEscrow(principalCents: bigint): EscrowLedger` validating `principalCents > 0n` and throwing a descriptive `Error` when `principalCents <= 0n` (REQ-002).
- [ ] 2.2 Return a fresh immutable `EscrowLedger` with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []` (REQ-001).

## 3. State-Transition Handlers & Dispatch Table (`applyEscrowEvent`)

- [ ] 3.1 Implement internal helper `validateDisbursement(ledger: EscrowLedger, event: EscrowEvent): void` to enforce `ledger.state === 'funded'` (REQ-004) and `1n <= event.amountCents <= ledger.heldCents` (REQ-005) with descriptive `Error` messages.
- [ ] 3.2 Implement `handleRelease(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` using exact `bigint` arithmetic to update `heldCents`, `releasedCents`, `appliedEventIds`, and transition `state` to `'closed'` iff `nextHeldCents === 0n` without mutating inputs (REQ-006, REQ-013, REQ-014).
- [ ] 3.3 Implement `handleRefund(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` using exact `bigint` arithmetic to update `heldCents`, `refundedCents`, `appliedEventIds`, and transition `state` to `'closed'` iff `nextHeldCents === 0n` without mutating inputs (REQ-007, REQ-013, REQ-014).
- [ ] 3.4 Implement `handleFreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` enforcing `event.amountCents === 0n` (REQ-008) and `ledger.state === 'funded'` (REQ-010), transitioning to `'frozen'` with unchanged balances and appended `eventId` (REQ-009, REQ-014).
- [ ] 3.5 Implement `handleUnfreeze(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` enforcing `event.amountCents === 0n` (REQ-008) and `ledger.state === 'frozen'` (REQ-012), transitioning to `'funded'` with unchanged balances and appended `eventId` (REQ-011, REQ-014).
- [ ] 3.6 Wire the typed lookup table `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` and implement exported `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with idempotency short-circuiting (`ledger.appliedEventIds.includes(event.eventId)`) before validation across all states (REQ-003) and a defensive `Error` guard for unsupported runtime actions.

## 4. Unit & Invariant Test Suite (`tests/escrow.test.ts`)

- [ ] 4.1 Create `tests/escrow.test.ts` using `node:test` and `node:assert/strict` with a reusable invariant assertion helper checking `heldCents + releasedCents + refundedCents === principalCents`, non-negativity, and `state === 'closed' <=> heldCents === 0n` (REQ-013).
- [ ] 4.2 Add unit tests for `openEscrow`: valid positive `bigint` principals (including values exceeding `Number.MAX_SAFE_INTEGER`) and descriptive `Error` throws for `0n` and negative principals (REQ-001, REQ-002).
- [ ] 4.3 Add unit tests for `release` and `refund`: partial release, partial refund, full disbursement triggering automatic `'closed'` transition, and rejection of `0n`, negative, or `> heldCents` amounts (REQ-005, REQ-006, REQ-007).
- [ ] 4.4 Add unit tests for `freeze` and `unfreeze`: valid `funded -> frozen -> funded` transitions, rejection of non-zero `amountCents` (`1n`, `-1n`), and rejection of illegal transitions (`freeze` while `'frozen'`/`'closed'`, `unfreeze` while `'funded'`/`'closed'`, and `release`/`refund` while `'frozen'`/`'closed'`) (REQ-004, REQ-008, REQ-009, REQ-010, REQ-011, REQ-012).
- [ ] 4.5 Add unit tests for idempotency and immutability: verify duplicate `eventId` replay returns the exact ledger unchanged in `'funded'`, `'frozen'`, and `'closed'` states without duplicating entries in `appliedEventIds` (REQ-003), and verify prior ledger snapshots and their `appliedEventIds` arrays are never mutated (REQ-014).

## 5. Verification

- [ ] 5.1 Run `node --test tests/escrow.test.ts` (and type-checking if configured) to confirm all tests pass under Node-native TypeScript (`erasableSyntaxOnly`) with zero errors.

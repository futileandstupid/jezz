# Tasks: Escrow Ledger (`src/escrow.ts`)

## 1. Public Types & Ledger Initialization (`src/escrow.ts`)

- [x] 1.1 Define and export `EscrowState`, `ActionKind`, `EscrowEvent`, and `EscrowLedger` in `src/escrow.ts` using Node-native TypeScript (`erasableSyntaxOnly`) with `readonly` properties, explicit type annotations, and no `any` (`REQ-TS-01`, `REQ-INV-03`).
- [x] 1.2 Implement and export `openEscrow(principalCents: bigint): EscrowLedger` in `src/escrow.ts`, throwing a descriptive `RangeError` when `principalCents <= 0n` and otherwise returning `{ principalCents, heldCents: principalCents, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }` (`REQ-OPEN-01`, `REQ-OPEN-02`, `REQ-INV-01`, `REQ-INV-02`).

## 2. Validation Helpers, Action Handlers & Table-Driven Dispatch (`src/escrow.ts`)

- [x] 2.1 Implement internal validation helpers `assertState`, `assertZeroAmount`, and `assertDisbursementAmount` with explicit parameter/return types, exact `bigint` comparisons, and descriptive `Error` / `RangeError` messages (`REQ-FREEZE-01`, `REQ-FREEZE-03`, `REQ-UNFREEZE-01`, `REQ-UNFREEZE-03`, `REQ-DISB-01`, `REQ-DISB-02`).
- [x] 2.2 Implement internal `handleRelease` and `handleRefund` handlers that enforce `'funded'` state and `1n <= event.amountCents <= ledger.heldCents`, update `heldCents` and `releasedCents`/`refundedCents` with `bigint` arithmetic, transition `state` to `'closed'` iff `nextHeldCents === 0n`, and return a new immutable `EscrowLedger` with `event.eventId` appended to a new `appliedEventIds` array (`REQ-DISB-03`, `REQ-DISB-04`, `REQ-INV-01`, `REQ-INV-02`, `REQ-INV-03`).
- [x] 2.3 Implement internal `handleFreeze` and `handleUnfreeze` handlers that enforce `event.amountCents === 0n` and valid source state (`'funded'` for `'freeze'`, `'frozen'` for `'unfreeze'`), returning a new immutable `EscrowLedger` with updated `state`, unchanged cent balances, and `event.eventId` appended (`REQ-FREEZE-02`, `REQ-UNFREEZE-02`, `REQ-INV-03`).
- [x] 2.4 Define internal `ActionHandler` and `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>`, and implement and export `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with the `ledger.appliedEventIds.includes(event.eventId)` idempotency short-circuit executed first, followed by `Object.hasOwn(ACTION_HANDLERS, event.action)` validation and lookup-table dispatch (`REQ-IDEM-01`, `REQ-ARCH-01`).

## 3. Unit Tests (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` (`describe`, `it`) and `node:assert/strict` importing from `'../src/escrow.ts'`, and add tests for `openEscrow` covering valid positive principals (including `bigint` values exceeding `Number.MAX_SAFE_INTEGER`) and error rejections for `0n` and negative principals (`REQ-OPEN-01`, `REQ-OPEN-02`, `REQ-INV-02`).
- [x] 3.2 Add tests for `'release'` and `'refund'` covering partial release, mixed partial refund + remaining release closing the escrow, single-step full release and full refund closing the escrow, strict `bigint` conservation (`heldCents + releasedCents + refundedCents === principalCents`) including values above `2^53`, out-of-range amount rejections (`0n`, negative, `> heldCents`), and rejections when `state` is `'frozen'` or `'closed'` (`REQ-DISB-01`, `REQ-DISB-02`, `REQ-DISB-03`, `REQ-DISB-04`, `REQ-INV-01`, `REQ-INV-02`).
- [x] 3.3 Add tests for `'freeze'` and `'unfreeze'` covering `'funded'` -> `'frozen'` -> `'funded'` transitions (and subsequent disbursement after unfreeze), non-zero `amountCents` rejections (`1n`, `-1n`), and illegal state transitions (`'freeze'` in `'frozen'` or `'closed'`, `'unfreeze'` in `'funded'` or `'closed'`) (`REQ-FREEZE-01`, `REQ-FREEZE-02`, `REQ-FREEZE-03`, `REQ-UNFREEZE-01`, `REQ-UNFREEZE-02`, `REQ-UNFREEZE-03`).
- [x] 3.4 Add tests for idempotency and immutability verifying duplicate `eventId` replay returns the exact `ledger` reference unchanged in `'funded'`, `'frozen'`, and `'closed'` states (including with altered `action` or `amountCents`), and verifying that neither valid nor failing `applyEscrowEvent` calls mutate prior `EscrowLedger` objects or their `appliedEventIds` arrays (`REQ-IDEM-01`, `REQ-INV-03`).

## 4. Verification

- [x] 4.1 Run `node --test tests/escrow.test.ts` (and TypeScript type-checking if configured) to verify all tests pass with Node-native TypeScript (`erasableSyntaxOnly`) compliance (`REQ-TS-01`).
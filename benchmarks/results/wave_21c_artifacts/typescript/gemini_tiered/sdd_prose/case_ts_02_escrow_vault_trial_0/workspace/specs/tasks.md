# Tasks: Escrow Ledger (`src/escrow.ts`)

## 1. Domain Types & Escrow Initialization (`src/escrow.ts`)

- [x] 1.1 Create `src/escrow.ts` and export the exact Node-native TypeScript (`erasableSyntaxOnly`, no `enum`, no `any`) public types: `EscrowState`, `ActionKind`, `readonly` `EscrowEvent`, and `readonly` `EscrowLedger`.
- [x] 1.2 Implement `assertPositivePrincipal` and `openEscrow(principalCents: bigint): EscrowLedger` so `principalCents <= 0n` throws a descriptive `RangeError` and valid principals return a new `'funded'` ledger with `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, and `appliedEventIds: []`.

## 2. Action Handlers & Table-Driven Dispatch (`src/escrow.ts`)

- [x] 2.1 Implement module-private validation helpers (`assertFundedForDisbursement`, `assertDisbursementAmount`, `assertZeroControlAmount`) enforcing `'funded'` state for disbursements, `1n <= amountCents <= heldCents`, and `amountCents === 0n` for freeze/unfreeze with descriptive `Error`/`RangeError` exceptions.
- [x] 2.2 Implement `handleRelease` and `handleRefund` using exact `bigint` arithmetic, automatic transition to `'closed'` iff `nextHeldCents === 0n`, strict cent conservation (`heldCents + releasedCents + refundedCents === principalCents`), and immutable append to `appliedEventIds`.
- [x] 2.3 Implement `handleFreeze` and `handleUnfreeze` enforcing `amountCents === 0n`, valid state transitions (`'funded' -> 'frozen'` and `'frozen' -> 'funded'`), unchanged cent balances, and immutable append to `appliedEventIds`.
- [x] 2.4 Define the typed `ACTION_HANDLERS: Readonly<Record<ActionKind, ActionHandler>>` lookup table and implement `applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger` with idempotency short-circuit (`ledger.appliedEventIds.includes(event.eventId)`) before any state/amount validation and a defensive `Object.prototype.hasOwnProperty.call` action check.

## 3. Unit Test Suite (`tests/escrow.test.ts`)

- [x] 3.1 Create `tests/escrow.test.ts` using `node:test` and `node:assert/strict` to test `openEscrow` for positive principals (including large `bigint` values exceeding `Number.MAX_SAFE_INTEGER`) and `RangeError` rejection of `0n` and negative principals (`-1n`, `-500n`).
- [x] 3.2 Add unit tests for partial and full `release` and `refund` flows, mixed release + refund auto-closure at `heldCents === 0n`, strict cent conservation after every transition, and out-of-bounds disbursement rejections (`0n`, `-1n`, `heldCents + 1n`).
- [x] 3.3 Add unit tests for `freeze` and `unfreeze` lifecycle transitions (`funded -> frozen -> funded` and subsequent disbursement), non-zero control amount rejections (`1n`, `-1n`), and invalid state transitions (`freeze` while `'frozen'`/`'closed'`, `unfreeze` while `'funded'`/`'closed'`, `release`/`refund` while `'frozen'`/`'closed'`).
- [x] 3.4 Add unit tests for idempotent `eventId` replay in `'funded'`, `'frozen'`, and `'closed'` states (including duplicate `eventId` with an otherwise-invalid payload) and immutability of input `EscrowLedger` and `appliedEventIds` across both succeeding and throwing calls.

## 4. Verification

- [x] 4.1 Run the `node:test` suite on `tests/escrow.test.ts` and verify TypeScript compatibility (`erasableSyntaxOnly`, strict typing, zero `any`) with all tests passing.

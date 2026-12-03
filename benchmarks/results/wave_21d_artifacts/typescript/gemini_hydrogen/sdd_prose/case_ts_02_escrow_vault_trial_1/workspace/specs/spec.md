# Escrow Ledger Specification (`src/escrow.ts`)

## 1. Overview

This specification defines the deterministic, immutable escrow ledger module (`src/escrow.ts`) and its `node:test` verification suite (`tests/escrow.test.ts`). The module targets Node-native TypeScript (`erasableSyntaxOnly`) using `bigint` integer cent arithmetic to guarantee strict conservation of principal funds across all state transitions and idempotent event applications.

## 2. Public API & Type Signatures

Module: `src/escrow.ts`
Test Suite: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`)

```ts
export type EscrowState = 'funded' | 'frozen' | 'closed';

export type ActionKind = 'release' | 'refund' | 'freeze' | 'unfreeze';

export interface EscrowEvent {
  readonly eventId: string;
  readonly action: ActionKind;
  readonly amountCents: bigint;
}

export interface EscrowLedger {
  readonly principalCents: bigint;
  readonly heldCents: bigint;
  readonly releasedCents: bigint;
  readonly refundedCents: bigint;
  readonly state: EscrowState;
  readonly appliedEventIds: readonly string[];
}

export function openEscrow(principalCents: bigint): EscrowLedger;

export function applyEscrowEvent(
  ledger: EscrowLedger,
  event: EscrowEvent,
): EscrowLedger;
```

## 3. Persona User Stories

1. **US-1 (Escrow Initiator / Buyer):** As an escrow initiator, I want to open an escrow ledger with a strictly positive `bigint` principal in cents, so that funds are safely held in a `'funded'` state with zero released or refunded amounts.
2. **US-2 (Settlement Operator):** As a settlement operator, I want to release or refund partial or full held amounts while the escrow is `'funded'`, so that payouts and buyer refunds are tracked with exact integer conservation and the escrow automatically transitions to `'closed'` when `heldCents` reaches `0n`.
3. **US-3 (Compliance / Risk Officer):** As a compliance officer, I want to freeze and unfreeze a funded escrow with `amountCents === 0n`, so that disbursements are blocked while frozen and can resume once unfrozen.
4. **US-4 (Idempotent Event Consumer):** As an event-driven backend service, I want duplicate `eventId` submissions to return the existing `EscrowLedger` unchanged in any state, so that at-least-once message delivery never double-spends or throws spurious errors.

## 4. EARS Requirements

### 4.1 Escrow Initialization (`openEscrow`)
- **REQ-1:** WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error` (or `RangeError`).
- **REQ-2:** WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents === principalCents`, `releasedCents === 0n`, `refundedCents === 0n`, `state === 'funded'`, and `appliedEventIds` equal to `[]`.

### 4.2 Idempotency (`applyEscrowEvent`)
- **REQ-3:** WHEN `applyEscrowEvent(ledger, event)` is called with an `event.eventId` that is already present in `ledger.appliedEventIds` in any `EscrowState` (`'funded'`, `'frozen'`, or `'closed'`), THE SYSTEM SHALL return `ledger` unchanged without mutating balances, `state`, or `appliedEventIds`.

### 4.3 Freeze & Unfreeze Actions
- **REQ-4:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` equal to `'freeze'` or `'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive error.
- **REQ-5:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` and `event.amountCents === 0n` while `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state === 'frozen'`, `event.eventId` appended to `appliedEventIds`, and all cent balances unchanged.
- **REQ-6:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` while `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive error.
- **REQ-7:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` and `event.amountCents === 0n` while `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state === 'funded'`, `event.eventId` appended to `appliedEventIds`, and all cent balances unchanged.
- **REQ-8:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` while `ledger.state` is `'funded'` or `'closed'`, THE SYSTEM SHALL throw a descriptive error.

### 4.4 Release & Refund Actions & Conservation
- **REQ-9:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` equal to `'release'` or `'refund'` while `ledger.state` is `'frozen'` or `'closed'`, THE SYSTEM SHALL throw a descriptive error.
- **REQ-10:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` equal to `'release'` or `'refund'` and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive error.
- **REQ-11:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'` in `'funded'` state and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents` decreases by `event.amountCents`, `releasedCents` increases by `event.amountCents`, `refundedCents` is unchanged, `event.eventId` is appended to `appliedEventIds`, and `state` is `'closed'` iff the resulting `heldCents === 0n` (otherwise `'funded'`).
- **REQ-12:** WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'refund'` in `'funded'` state and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents` decreases by `event.amountCents`, `refundedCents` increases by `event.amountCents`, `releasedCents` is unchanged, `event.eventId` is appended to `appliedEventIds`, and `state` is `'closed'` iff the resulting `heldCents === 0n` (otherwise `'funded'`).
- **REQ-13:** FOR EVERY valid `EscrowLedger` returned by `openEscrow` or `applyEscrowEvent`, THE SYSTEM SHALL preserve exact conservation of principal: `ledger.heldCents + ledger.releasedCents + ledger.refundedCents === ledger.principalCents`.

## 5. Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- GIVEN a positive principal `10_000n`
- WHEN `openEscrow(10_000n)` is called
- THEN it returns a ledger with `principalCents: 10_000n`, `heldCents: 10_000n`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.

#### Scenario: Reject non-positive principal on open
- GIVEN `principalCents` of `0n` or `-500n`
- WHEN `openEscrow(principalCents)` is called
- THEN it throws an error.

#### Scenario: Partial release and partial refund followed by full close
- GIVEN an open ledger with `principalCents: 10_000n`
- WHEN a `'release'` event of `6_000n` (`evt-1`) is applied, followed by a `'refund'` event of `4_000n` (`evt-2`)
- THEN after `evt-1`, `heldCents === 4_000n`, `releasedCents === 6_000n`, `refundedCents === 0n`, and `state === 'funded'`
- AND after `evt-2`, `heldCents === 0n`, `releasedCents === 6_000n`, `refundedCents === 4_000n`, `state === 'closed'`, and `heldCents + releasedCents + refundedCents === principalCents`.

#### Scenario: Duplicate eventId is idempotent in any state
- GIVEN a ledger in `'funded'`, `'frozen'`, or `'closed'` state that already has `'evt-1'` in `appliedEventIds`
- WHEN `applyEscrowEvent` is called again with `eventId: 'evt-1'` (even with any action or amount)
- THEN it returns the exact `ledger` unchanged without throwing.

#### Scenario: Freeze blocks release/refund until unfrozen
- GIVEN a `'funded'` ledger with `heldCents: 5_000n`
- WHEN a `'freeze'` event with `amountCents: 0n` (`evt-freeze`) is applied
- THEN `state` becomes `'frozen'`
- AND a subsequent `'release'` or `'refund'` event throws an error
- WHEN an `'unfreeze'` event with `amountCents: 0n` (`evt-unfreeze`) is applied
- THEN `state` returns to `'funded'` and subsequent valid `'release'` or `'refund'` events succeed.

#### Scenario: Invalid freeze/unfreeze amount or invalid release/refund amount
- GIVEN a `'funded'` ledger with `heldCents: 5_000n`
- WHEN a `'freeze'` event with `amountCents: 100n` is applied, OR a `'release'` event with `amountCents: 0n` or `amountCents: 5_001n` is applied
- THEN `applyEscrowEvent` throws an error and does not modify the original ledger.

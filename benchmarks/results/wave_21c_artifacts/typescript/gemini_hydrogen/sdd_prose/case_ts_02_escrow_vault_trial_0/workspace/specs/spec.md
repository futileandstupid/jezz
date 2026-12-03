# Specification: Escrow Ledger (`src/escrow.ts`)

## Overview

This specification defines the `src/escrow.ts` Node-native TypeScript (`erasableSyntaxOnly`) module and its corresponding `node:test` verification suite in `tests/escrow.test.ts`. The module implements an immutable, exact-integer (`bigint`) escrow ledger supporting idempotent event application, state transitions (`funded`, `frozen`, `closed`), and strict principal conservation.

## Public API & Signatures

Target module: `src/escrow.ts`  
Test module: `tests/escrow.test.ts` (`node:test`)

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

export function applyEscrowEvent(ledger: EscrowLedger, event: EscrowEvent): EscrowLedger;
```

## User Stories

### US-1: Open an Escrow Ledger
As a payment platform engineer, I want to initialize an escrow ledger with a strictly positive `bigint` principal amount, so that funds are tracked accurately in exact integer cents from the start.

### US-2: Idempotent Event Processing
As a distributed ledger consumer, I want duplicate `eventId` submissions to return the existing ledger unchanged regardless of state, so that at-least-once event delivery never double-counts releases, refunds, or state transitions.

### US-3: Freeze and Unfreeze Funds
As a compliance officer, I want to freeze a funded escrow and later unfreeze it with zero-cent events, so that disputed funds cannot be released or refunded while under review.

### US-4: Release and Refund with Principal Conservation
As an escrow settlement service, I want to partially or fully release or refund held funds while in the `funded` state, so that `principalCents` is strictly conserved (`heldCents + releasedCents + refundedCents === principalCents`) and the escrow automatically transitions to `closed` when `heldCents` reaches `0n`.

## EARS Requirements

### REQ-1: Ledger Initialization
- **REQ-1.1**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents` equal to `principalCents`, `releasedCents` equal to `0n`, `refundedCents` equal to `0n`, `state` equal to `'funded'`, and `appliedEventIds` equal to `[]`.
- **REQ-1.2**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.

### REQ-2: Idempotent Duplicate Event Handling
- **REQ-2.1**: WHEN `applyEscrowEvent(ledger, event)` is called and `event.eventId` is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged in any state (`'funded'`, `'frozen'`, or `'closed'`), without throwing.

### REQ-3: Freeze and Unfreeze Transitions
- **REQ-3.1**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` or `event.action === 'unfreeze'` and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.2**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, `event.eventId` appended to `appliedEventIds`, and all cent balances unchanged.
- **REQ-3.3**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'freeze'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-3.4**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, `event.eventId` appended to `appliedEventIds`, and all cent balances unchanged.
- **REQ-3.5**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'unfreeze'`, and `ledger.state !== 'frozen'` (`'funded'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.

### REQ-4: Release and Refund Operations
- **REQ-4.1**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'release'` or `'refund'`, and `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.2**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'release'` or `'refund'`, and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
- **REQ-4.3**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'release'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents` reduced by `event.amountCents`, `releasedCents` increased by `event.amountCents`, `event.eventId` appended to `appliedEventIds`, and `state` set to `'closed'` if and only if the resulting `heldCents === 0n` (otherwise `'funded'`).
- **REQ-4.4**: WHEN `applyEscrowEvent(ledger, event)` is called with a non-duplicate `eventId`, `event.action === 'refund'`, `ledger.state === 'funded'`, and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` with `heldCents` reduced by `event.amountCents`, `refundedCents` increased by `event.amountCents`, `event.eventId` appended to `appliedEventIds`, and `state` set to `'closed'` if and only if the resulting `heldCents === 0n` (otherwise `'funded'`).

### REQ-5: Principal Conservation & Immutability
- **REQ-5.1**: AFTER any successful `openEscrow` or `applyEscrowEvent` call, THE SYSTEM SHALL guarantee `ledger.principalCents === ledger.heldCents + ledger.releasedCents + ledger.refundedCents` using exact `bigint` arithmetic.
- **REQ-5.2**: WHEN `applyEscrowEvent` produces an updated ledger, THE SYSTEM SHALL NOT mutate the input `ledger` or its `appliedEventIds` array.

## Acceptance Scenarios

#### Scenario: Open escrow with valid positive principal
- **GIVEN** a positive principal amount `10000n`
- **WHEN** `openEscrow(10000n)` is called
- **THEN** it returns `{ principalCents: 10000n, heldCents: 10000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`

#### Scenario: Reject non-positive principal on open
- **GIVEN** a principal amount of `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** it throws an `Error`

#### Scenario: Duplicate eventId is idempotent across any state
- **GIVEN** an `EscrowLedger` in `'funded'`, `'frozen'`, or `'closed'` state whose `appliedEventIds` already contains `'evt-1'`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'evt-1', action: 'release', amountCents: 100n })` (or any other action/amount) is called
- **THEN** it returns `ledger` unchanged without throwing

#### Scenario: Partial release keeps state funded and conserves principal
- **GIVEN** a `'funded'` ledger with `principalCents: 1000n` and `heldCents: 1000n`
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'evt-rel-1', action: 'release', amountCents: 400n }`
- **THEN** the returned ledger has `heldCents: 600n`, `releasedCents: 400n`, `refundedCents: 0n`, `state: 'funded'`, `appliedEventIds: ['evt-rel-1']`, and `heldCents + releasedCents + refundedCents === 1000n`

#### Scenario: Full remaining release or refund closes the escrow
- **GIVEN** a `'funded'` ledger with `principalCents: 1000n`, `heldCents: 600n`, `releasedCents: 400n`, `refundedCents: 0n`
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'evt-ref-1', action: 'refund', amountCents: 600n }`
- **THEN** the returned ledger has `heldCents: 0n`, `releasedCents: 400n`, `refundedCents: 600n`, `state: 'closed'`, and `heldCents + releasedCents + refundedCents === 1000n`

#### Scenario: Freeze and unfreeze require zero amount and valid state
- **GIVEN** a `'funded'` ledger
- **WHEN** `applyEscrowEvent` is called with `{ eventId: 'evt-frz', action: 'freeze', amountCents: 0n }`
- **THEN** the ledger transitions to `'frozen'`
- **WHEN** `applyEscrowEvent` is called on the `'frozen'` ledger with `{ eventId: 'evt-unfrz', action: 'unfreeze', amountCents: 0n }`
- **THEN** the ledger transitions back to `'funded'`

#### Scenario: Freeze or unfreeze with non-zero amount throws
- **GIVEN** a `'funded'` or `'frozen'` ledger
- **WHEN** `applyEscrowEvent` is called with `action: 'freeze'` or `'unfreeze'` and `amountCents: 10n`
- **THEN** it throws an `Error`

#### Scenario: Release or refund in frozen or closed state throws
- **GIVEN** a ledger in `'frozen'` or `'closed'` state
- **WHEN** `applyEscrowEvent` is called with a new `eventId` and `action: 'release'` or `'refund'`
- **THEN** it throws an `Error`

#### Scenario: Release or refund with out-of-range amount throws
- **GIVEN** a `'funded'` ledger with `heldCents: 500n`
- **WHEN** `applyEscrowEvent` is called with a new `eventId`, `action: 'release'` or `'refund'`, and `amountCents: 0n`, `-1n`, or `501n`
- **THEN** it throws an `Error`

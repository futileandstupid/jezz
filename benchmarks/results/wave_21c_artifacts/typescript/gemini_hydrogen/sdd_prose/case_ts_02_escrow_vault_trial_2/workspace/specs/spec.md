# Escrow Ledger Specification

## Overview

This specification defines the `src/escrow.ts` module and its `node:test` verification suite in `tests/escrow.test.ts`. The module models an immutable, exact-integer (`bigint`) escrow ledger that conserves principal cents across `release`, `refund`, `freeze`, and `unfreeze` events with idempotent event application.

Target runtime: Node-native TypeScript (`erasableSyntaxOnly`), with explicit parameter/return type annotations, `readonly` interfaces, no `any`, and exact `bigint` arithmetic.

## Public API & Signatures (`src/escrow.ts`)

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
As a marketplace platform operator, I want to initialize an escrow ledger with a positive integer `principalCents`, so that funds are tracked accurately in `heldCents` from the moment the escrow is funded.

### US-2: Release or Refund Held Funds
As an escrow settlement service, I want to apply `release` and `refund` events against a funded escrow, so that partial or full payouts conserve `principalCents` and automatically close the escrow when `heldCents` reaches `0n`.

### US-3: Freeze and Unfreeze Disputed Escrows
As a dispute resolution officer, I want to `freeze` a funded escrow and later `unfreeze` it, so that disbursements are blocked during a dispute and can resume once resolved.

### US-4: Idempotent Event Application
As an event-driven payment processor, I want duplicate `eventId` deliveries to return the existing ledger unchanged in any state, so that at-least-once event delivery never double-counts funds or fails on replays.

## EARS Requirements

1. **Positive Principal Initialization**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw an `Error` describing the invalid principal amount.
2. **Funded Initial State**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return an `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.
3. **Idempotent Duplicate Event Handling**: WHEN `applyEscrowEvent(ledger, event)` is called and `event.eventId` is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged regardless of `ledger.state` or `event` payload.
4. **Non-Empty Event ID Validation**: WHEN `applyEscrowEvent(ledger, event)` is called with an empty `event.eventId`, THE SYSTEM SHALL throw an `Error`.
5. **Freeze Amount & State Validation**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` and a new `eventId`, THE SYSTEM SHALL throw an `Error` if `event.amountCents !== 0n` or if `ledger.state !== 'funded'`; otherwise THE SYSTEM SHALL transition `state` to `'frozen'` and append `event.eventId` to `appliedEventIds`.
6. **Unfreeze Amount & State Validation**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` and a new `eventId`, THE SYSTEM SHALL throw an `Error` if `event.amountCents !== 0n` or if `ledger.state !== 'frozen'`; otherwise THE SYSTEM SHALL transition `state` to `'funded'` and append `event.eventId` to `appliedEventIds`.
7. **Release & Refund State Validation**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` in `['release', 'refund']` and a new `eventId`, THE SYSTEM SHALL throw an `Error` if `ledger.state !== 'funded'` (i.e., `'frozen'` or `'closed'`).
8. **Release & Refund Bounds Validation**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action` in `['release', 'refund']` on a `'funded'` ledger, THE SYSTEM SHALL throw an `Error` if `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`.
9. **Release Accounting & Auto-Close**: WHEN a valid `'release'` event is applied to a `'funded'` ledger, THE SYSTEM SHALL subtract `event.amountCents` from `heldCents`, add `event.amountCents` to `releasedCents`, append `event.eventId` to `appliedEventIds`, and set `state` to `'closed'` if and only if the new `heldCents === 0n` (otherwise `'funded'`).
10. **Refund Accounting & Auto-Close**: WHEN a valid `'refund'` event is applied to a `'funded'` ledger, THE SYSTEM SHALL subtract `event.amountCents` from `heldCents`, add `event.amountCents` to `refundedCents`, append `event.eventId` to `appliedEventIds`, and set `state` to `'closed'` if and only if the new `heldCents === 0n` (otherwise `'funded'`).
11. **Principal Conservation Invariant**: WHEN any sequence of valid operations is applied to an `EscrowLedger`, THE SYSTEM SHALL preserve `ledger.heldCents + ledger.releasedCents + ledger.refundedCents === ledger.principalCents` and never mutate the input `ledger`.

## Acceptance Scenarios

#### Scenario: Opening an escrow with positive principal
- GIVEN a valid principal of `10000n` cents
- WHEN `openEscrow(10000n)` is called
- THEN it returns `{ principalCents: 10000n, heldCents: 10000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`

#### Scenario: Opening an escrow with zero or negative principal fails
- GIVEN a principal of `0n` or `-500n`
- WHEN `openEscrow(principalCents)` is called
- THEN it throws an `Error`

#### Scenario: Partial release followed by full refund closes the escrow
- GIVEN a funded escrow opened with `1000n` cents
- WHEN a `'release'` event `{ eventId: 'e1', action: 'release', amountCents: 400n }` is applied
- THEN `heldCents` is `600n`, `releasedCents` is `400n`, `refundedCents` is `0n`, `state` is `'funded'`, and `appliedEventIds` is `['e1']`
- WHEN a `'refund'` event `{ eventId: 'e2', action: 'refund', amountCents: 600n }` is applied
- THEN `heldCents` is `0n`, `releasedCents` is `400n`, `refundedCents` is `600n`, `state` is `'closed'`, `appliedEventIds` is `['e1', 'e2']`, and `heldCents + releasedCents + refundedCents === principalCents`

#### Scenario: Freeze blocks release/refund until unfrozen
- GIVEN a funded escrow with `500n` held
- WHEN `{ eventId: 'f1', action: 'freeze', amountCents: 0n }` is applied
- THEN `state` becomes `'frozen'`
- WHEN `{ eventId: 'r1', action: 'release', amountCents: 100n }` or `{ eventId: 'rf1', action: 'refund', amountCents: 100n }` is applied
- THEN it throws an `Error`
- WHEN `{ eventId: 'u1', action: 'unfreeze', amountCents: 0n }` is applied
- THEN `state` becomes `'funded'` and subsequent valid `'release'`/`'refund'` events succeed

#### Scenario: Non-zero amount on freeze or unfreeze fails
- GIVEN a funded or frozen escrow
- WHEN `'freeze'` or `'unfreeze'` is applied with `amountCents !== 0n` (e.g., `1n` or `-1n`)
- THEN it throws an `Error`

#### Scenario: Out-of-bounds release or refund fails
- GIVEN a funded escrow with `500n` held
- WHEN `'release'` or `'refund'` is applied with `amountCents` equal to `0n`, `-10n`, or `501n`
- THEN it throws an `Error`

#### Scenario: Duplicate eventId is idempotent in any state
- GIVEN an escrow in `'funded'`, `'frozen'`, or `'closed'` state that already has `'e1'` in `appliedEventIds`
- WHEN `applyEscrowEvent(ledger, { eventId: 'e1', action: 'release', amountCents: 9999n })` is called
- THEN it returns `ledger` unchanged without throwing

#### Scenario: Closed escrow rejects new release, refund, freeze, or unfreeze events
- GIVEN a `'closed'` escrow
- WHEN `applyEscrowEvent` is called with any new `eventId`
- THEN it throws an `Error`

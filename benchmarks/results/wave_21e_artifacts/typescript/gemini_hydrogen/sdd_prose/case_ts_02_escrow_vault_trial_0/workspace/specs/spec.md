# Specification: Escrow Ledger (`src/escrow.ts`)

## Overview

This specification defines the `src/escrow.ts` module and its `node:test` suite `tests/escrow.test.ts` for managing an immutable, idempotent, exact-integer (`bigint`) escrow ledger. All monetary amounts are represented in integer cents using `bigint` so that `principalCents === heldCents + releasedCents + refundedCents` is strictly conserved across every valid state transition.

Target runtime: Node-native TypeScript (`erasableSyntaxOnly`), with explicit parameter/return type annotations, `readonly` interfaces, and no `any`.

---

## Public Module & API Signatures (`src/escrow.ts`)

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

Test module path: `tests/escrow.test.ts` (using `node:test` and `node:assert/strict`).

---

## Persona User Stories

1. **Escrow Originator**
   As a marketplace platform, I want to open an escrow ledger with a strictly positive `bigint` principal amount in cents, so that funds are tracked with zero floating-point rounding error from inception.

2. **Escrow Operator**
   As an escrow operator, I want to apply `release`, `refund`, `freeze`, and `unfreeze` events to an `EscrowLedger`, so that funds can be disbursed, returned, or placed on hold while strictly conserving `principalCents`.

3. **Retry-Safe Integrator**
   As a payment webhook consumer, I want duplicate `eventId` deliveries to return the existing `EscrowLedger` unchanged regardless of its current state, so that at-least-once event delivery never double-spends or fails spuriously.

4. **Compliance Auditor**
   As a compliance auditor, I want `EscrowLedger` to be immutable and record `appliedEventIds` in order alongside exact cent balances, so that every cent of `principalCents` is accounted for at all times.

---

## EARS Requirements

1. **Opening an Escrow**
   - **REQ-01**: WHEN `openEscrow(principalCents)` is called with `principalCents <= 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
   - **REQ-02**: WHEN `openEscrow(principalCents)` is called with `principalCents > 0n`, THE SYSTEM SHALL return a new `EscrowLedger` with `principalCents`, `heldCents: principalCents`, `releasedCents: 0n`, `refundedCents: 0n`, `state: 'funded'`, and `appliedEventIds: []`.

2. **Idempotent Event Deduplication**
   - **REQ-03**: WHEN `applyEscrowEvent(ledger, event)` is called and `event.eventId` is already present in `ledger.appliedEventIds`, THE SYSTEM SHALL return `ledger` unchanged in any `EscrowState` (`'funded'`, `'frozen'`, or `'closed'`), without throwing even if the event's `action` or `amountCents` would otherwise be invalid for the current state.

3. **Freeze and Unfreeze Transitions**
   - **REQ-04**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` or `event.action === 'unfreeze'` (and `event.eventId` is new) and `event.amountCents !== 0n`, THE SYSTEM SHALL throw a descriptive `Error`.
   - **REQ-05**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'`, `event.amountCents === 0n`, and `ledger.state === 'funded'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'frozen'`, `appliedEventIds` extended by `event.eventId`, and all cent balances unchanged.
   - **REQ-06**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'freeze'` and `ledger.state !== 'funded'` (i.e., `'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
   - **REQ-07**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'`, `event.amountCents === 0n`, and `ledger.state === 'frozen'`, THE SYSTEM SHALL return a new `EscrowLedger` with `state: 'funded'`, `appliedEventIds` extended by `event.eventId`, and all cent balances unchanged.
   - **REQ-08**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'unfreeze'` and `ledger.state !== 'frozen'` (i.e., `'funded'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.

4. **Release and Refund Transitions & Principal Conservation**
   - **REQ-09**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'` or `event.action === 'refund'` (and `event.eventId` is new) while `ledger.state !== 'funded'` (`'frozen'` or `'closed'`), THE SYSTEM SHALL throw a descriptive `Error`.
   - **REQ-10**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'` or `event.action === 'refund'` in `'funded'` state and `event.amountCents < 1n` or `event.amountCents > ledger.heldCents`, THE SYSTEM SHALL throw a descriptive `Error`.
   - **REQ-11**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'release'` in `'funded'` state and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents` decreases by `event.amountCents`, `releasedCents` increases by `event.amountCents`, `refundedCents` is unchanged, `appliedEventIds` is extended by `event.eventId`, and `state` is `'closed'` if and only if the new `heldCents === 0n` (otherwise `'funded'`).
   - **REQ-12**: WHEN `applyEscrowEvent(ledger, event)` is called with `event.action === 'refund'` in `'funded'` state and `1n <= event.amountCents <= ledger.heldCents`, THE SYSTEM SHALL return a new `EscrowLedger` where `heldCents` decreases by `event.amountCents`, `refundedCents` increases by `event.amountCents`, `releasedCents` is unchanged, `appliedEventIds` is extended by `event.eventId`, and `state` is `'closed'` if and only if the new `heldCents === 0n` (otherwise `'funded'`).
   - **REQ-13**: ACROSS all valid `EscrowLedger` states returned by `openEscrow` and `applyEscrowEvent`, THE SYSTEM SHALL conserve `principalCents` such that `heldCents + releasedCents + refundedCents === principalCents` and never mutate the input `ledger` or `ledger.appliedEventIds`.

---

## Acceptance Scenarios

#### Scenario: Open a valid escrow ledger
- **GIVEN** a positive principal amount `10000n` (representing $100.00)
- **WHEN** `openEscrow(10000n)` is called
- **THEN** it returns `{ principalCents: 10000n, heldCents: 10000n, releasedCents: 0n, refundedCents: 0n, state: 'funded', appliedEventIds: [] }`

#### Scenario: Reject non-positive principal on open
- **GIVEN** `principalCents` is `0n` or `-500n`
- **WHEN** `openEscrow(principalCents)` is called
- **THEN** an `Error` is thrown

#### Scenario: Partial release followed by partial refund closes escrow
- **GIVEN** a `'funded'` ledger with `principalCents: 1000n`, `heldCents: 1000n`
- **WHEN** `{ eventId: 'e1', action: 'release', amountCents: 600n }` is applied, followed by `{ eventId: 'e2', action: 'refund', amountCents: 400n }`
- **THEN** after `'e1'`, `heldCents` is `400n`, `releasedCents` is `600n`, `state` is `'funded'`, and `appliedEventIds` is `['e1']`
- **AND** after `'e2'`, `heldCents` is `0n`, `releasedCents` is `600n`, `refundedCents` is `400n`, `state` is `'closed'`, `appliedEventIds` is `['e1', 'e2']`, and `heldCents + releasedCents + refundedCents === principalCents`

#### Scenario: Duplicate eventId is idempotent in any state
- **GIVEN** a ledger in `'funded'`, `'frozen'`, or `'closed'` state whose `appliedEventIds` already contains `'e1'`
- **WHEN** `applyEscrowEvent(ledger, { eventId: 'e1', action: 'release', amountCents: 999999n })` is called
- **THEN** it returns `ledger` unchanged without throwing and without modifying balances or `appliedEventIds`

#### Scenario: Freeze and unfreeze require zero amount and valid state
- **GIVEN** a `'funded'` ledger with `heldCents: 500n`
- **WHEN** `{ eventId: 'f1', action: 'freeze', amountCents: 0n }` is applied
- **THEN** `state` becomes `'frozen'` with `heldCents: 500n` and `appliedEventIds: ['f1']`
- **WHEN** `{ eventId: 'u1', action: 'unfreeze', amountCents: 0n }` is subsequently applied
- **THEN** `state` returns to `'funded'` with `heldCents: 500n` and `appliedEventIds: ['f1', 'u1']`

#### Scenario: Reject non-zero amount on freeze or unfreeze
- **GIVEN** a `'funded'` or `'frozen'` ledger
- **WHEN** `freeze` or `unfreeze` is applied with `amountCents: 1n`
- **THEN** an `Error` is thrown

#### Scenario: Reject release or refund when frozen or closed
- **GIVEN** a ledger in `'frozen'` or `'closed'` state
- **WHEN** a new `release` or `refund` event is applied
- **THEN** an `Error` is thrown

#### Scenario: Reject out-of-bounds release or refund amounts
- **GIVEN** a `'funded'` ledger with `heldCents: 500n`
- **WHEN** a new `release` or `refund` event is applied with `amountCents: 0n`, `-10n`, or `501n`
- **THEN** an `Error` is thrown
